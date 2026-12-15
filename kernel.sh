#!/usr/bin/env bash
# SolOS 0.6 · Minimal Custom Kernel Builder (Ubuntu 24.04 / WSL2)
set -euo pipefail

src=$(cd "$(dirname "$0")" && pwd)
base=${SOL_BUILD:-$HOME/solbuild}
stage=$base/stage
kver=${KERNEL_VERSION:-6.8.12}
config="$src/kernel/solos.config"

if [[ ${1:-} == "--check-only" ]]; then
    [[ -f $config ]] || { echo "Config ausente: $config" >&2; exit 1; }
    for req in CONFIG_EFI_STUB=y CONFIG_USB_XHCI_PCI=y CONFIG_EXT4_FS=y CONFIG_EXFAT_FS=y; do
        grep -qx "$req" "$config" || { echo "Faltando $req em $config" >&2; exit 1; }
    done
    for off in CONFIG_ATA CONFIG_BLK_DEV_NVME CONFIG_NETDEVICES CONFIG_WLAN CONFIG_BT; do
        grep -qx "# $off is not set" "$config" || { echo "Isolamento ausente para $off" >&2; exit 1; }
    done
    echo "kernel/solos.config OK"
    exit 0
fi

mkdir -p "$base/kernel" "$stage/boot"
cd "$base/kernel"

tarball="linux-${kver}.tar.xz"
if [[ -n ${KERNEL_SRC:-} ]]; then
    kdir="$KERNEL_SRC"
else
    major=${kver%%.*}
    url="https://cdn.kernel.org/pub/linux/kernel/v${major}.x/${tarball}"
    [[ -f $tarball ]] || curl -fLsS --retry 3 -C - "$url" -o "$tarball.part"
    [[ -f $tarball ]] || mv "$tarball.part" "$tarball"
    kdir="$PWD/linux-${kver}"
    [[ -d $kdir ]] || tar -xf "$tarball"
fi

cd "$kdir"
make defconfig
./scripts/kconfig/merge_config.sh -m .config "$config"
make olddefconfig
make -j"$(nproc)" bzImage modules

release=$(make -s kernelrelease)
cp arch/x86/boot/bzImage "$stage/boot/vmlinuz-${release}"
make INSTALL_MOD_PATH="$stage" modules_install
depmod -b "$stage" "$release"

echo "Kernel personalizado pronto: $release"
echo "Para compilar o SolOS com ele: KERNEL=$release bash build.sh"
