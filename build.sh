#!/usr/bin/env bash
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
base=${SOL_BUILD:-$HOME/solbuild}
stage=$base/stage
export PATH="$stage/usr/bin:$stage/usr/sbin:$PATH"
k=${KERNEL:-6.8.0-151-generic}
work=$(mktemp -d "$base/work.XXXXXXXX")
cd "$work"
echo "$work"
mkdir -p root/{bin,dev,proc,sys,tmp,data,usr/{bin,lib,local/lib},lib64,lib/x86_64-linux-gnu}
cp "$stage/usr/bin/busybox" root/bin/
cp -L /usr/bin/python3 /usr/bin/setpriv /usr/sbin/blkid root/usr/bin/
cp -L /usr/bin/loadkeys root/usr/bin/
cp -L /usr/bin/setfont root/usr/bin/
gzip -dc /usr/share/consolefonts/Lat15-VGA16.psf.gz > root/lat15.psf
ckbcomp -model abnt2 -layout br > root/abnt2.map
echo 'compose as usual for "iso-8859-1"' >> root/abnt2.map
loadkeys -u -m root/abnt2.map >/dev/null
cp -r /usr/lib/python3.12 root/usr/lib/
mkdir -p root/usr/lib/locale
cp -r /usr/lib/locale/C.utf8 root/usr/lib/locale/
cp "$src"/sol.py root/
mkdir -p root/src/solos root/usr/share/terminfo/l
cp "$src"/src/solos/*.py root/src/solos/
cp -L /usr/share/terminfo/l/linux root/usr/share/terminfo/l/
tr -d '\r' < "$src/init" > root/init
chmod +x root/init
uuid=${DATA_UUID:-$(cat /proc/sys/kernel/random/uuid)}
python3 -c 'import uuid,sys;print(uuid.UUID(sys.argv[1]))' "$uuid" > root/data.uuid
if [[ ${DEMO:-0} == 1 ]]; then sed -i "2i export SOL_TOKENS=8" root/init; fi
if [[ -n ${RUNTIME:-} ]]; then
    cp -L "$RUNTIME/llama-server" root/usr/bin/
    cp -a "$RUNTIME"/*.so* root/usr/bin/
fi
if [[ -n ${RUST_BIN_DIR:-} ]]; then
    for bin in solos solos-loader sol-sync; do
        [[ -x "$RUST_BIN_DIR/$bin" ]] && cp -L "$RUST_BIN_DIR/$bin" root/usr/bin/
    done
fi
if [[ -n ${NVIDIA_ROOT:-} ]]; then
    cp -r "$NVIDIA_ROOT"/. root/
fi
for exe in root/usr/bin/* root/usr/lib/python3.12/lib-dynload/*.so; do
    LD_LIBRARY_PATH="$work/root/usr/bin:$work/root/usr/local/lib" ldd "$exe"
done > dependencies
if grep 'not found' dependencies; then exit 1; fi
awk '/=> \// {print $3}' dependencies | sort -u | while read -r lib; do
    [[ $lib == "$work/"* ]] || cp -L "$lib" root/lib/x86_64-linux-gnu/
done
cp -L /lib64/ld-linux-x86-64.so.2 root/lib64/
touch root/modules
for mod in xhci_pci usb_storage uas hid_generic usbhid k10temp nls_utf8 exfat ${EXTRA_MODULES:-}; do
    modprobe -d "$stage" -S "$k" --show-depends "$mod" | while read -r action path rest; do
        [[ $action == insmod ]] || continue
        dest=/lib/$(basename "$path" .zst)
        if [[ ! -f root$dest ]]; then
            case $path in
                *.zst) zstd -dq "$path" -o "root$dest" ;;
                *.ko) cp "$path" "root$dest" ;;
                *) exit 1 ;;
            esac
            echo "$dest" >> root/modules
        fi
    done
done
(cd root; find . -exec touch -h -d @1700000000 {} +; find . -print0 | LC_ALL=C sort -z | cpio --null --reproducible --owner=0:0 -o -H newc | if [[ ${INITRD_COMP:-gzip} == zstd ]]; then zstd -q -19 -T0; else gzip -1n; fi > ../initrd)
printf 'ID=solos\nNAME=SolOS\nVERSION_ID=1.0.0\n' > osrel
printf '%s' "quiet loglevel=3 initcall_blacklist=piix_init,sis_pci_driver_init,ata_generic_pci_driver_init console=tty0 ${CONSOLE:-}" > cmdline
vmlinuz=${KERNEL_IMAGE:-$stage/boot/vmlinuz-$k}
[[ -f $vmlinuz ]] || { echo "Kernel ausente: $vmlinuz" >&2; exit 1; }
stub=$stage/usr/lib/systemd/boot/efi/linuxx64.efi.stub
image_base=0x$(objdump -p "$stub" | awk '$1=="ImageBase"{print $2}')
objcopy --add-section .osrel=osrel --change-section-vma .osrel=$((image_base+0x20000)) \
  --add-section .cmdline=cmdline --change-section-vma .cmdline=$((image_base+0x30000)) \
  --add-section .linux="$vmlinuz" --change-section-vma .linux=$((image_base+0x2000000)) \
  --add-section .initrd=initrd --change-section-vma .initrd=$((image_base+0x5000000)) \
  "$stub" BOOTX64.EFI
python3 -c 'import hashlib,json,pathlib
with open("BOOTX64.EFI", "rb") as f:
    digest = hashlib.file_digest(f, "sha256").hexdigest()
pathlib.Path("BOOTX64.EFI.json").write_text(json.dumps({
    "schema": 1, "data_uuid": pathlib.Path("root/data.uuid").read_text().strip(),
    "sha256": digest
}) + "\n")'
esp=${ESP_MIB:-128}
data=${DATA_MIB:-128}
truncate -s "$esp"M esp.fat
mkfs.fat -F32 esp.fat
mmd -i esp.fat ::EFI ::EFI/BOOT
mcopy -i esp.fat BOOTX64.EFI ::EFI/BOOT/
mkdir empty
truncate -s "$data"M data.ext4
mkfs.ext4 -q -U "$(cat root/data.uuid)" -L SOL_DATA -d "${SEED:-$work/empty}" data.ext4
truncate -s "$((esp+data+2))M" sol.img
printf 'label: gpt\nstart=2048,size=%s,type=U\nsize=%s,type=L\n' "$((esp*2048))" "$((data*2048))" | sfdisk sol.img >/dev/null
dd if=esp.fat of=sol.img bs=1M seek=1 conv=notrunc,sparse status=none
dd if=data.ext4 of=sol.img bs=1M seek=$((esp+1)) conv=notrunc,sparse status=none
sfdisk --verify sol.img
echo "$work/sol.img"
