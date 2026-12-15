#!/usr/bin/env bash
set -euo pipefail
stage=${SOL_BUILD:-$HOME/solbuild}/stage/usr
export QEMU_MODULE_DIR=$stage/lib/x86_64-linux-gnu/qemu LD_LIBRARY_PATH=$stage/lib/x86_64-linux-gnu
name=$1
image=$2
delay=$3
send() {
    for k in "$@"; do echo "sendkey $k"; sleep .25; done
}
{
    sleep "$delay"
    echo "screendump out/$name-start.png -f png"
    send f3
    sleep 2
    echo "screendump out/$name-focus.png -f png"
    send f3
    sleep 1
    send slash h i s t o r i c o ret
    sleep 2
    echo "screendump out/$name-history.png -f png"
    send f2
    sleep 2
    echo "screendump out/$name-models.png -f png"
    send esc
    sleep 1
    send f10 s
} | timeout "$((delay+50))" "$stage/bin/qemu-system-x86_64" -cpu max -machine q35 -m 8192 -smp 4 \
  -L "$stage/share/seabios" -L "$stage/share/qemu" \
  -drive if=pflash,format=raw,readonly=on,file=$stage/share/OVMF/OVMF_CODE_4M.fd \
  -drive if=pflash,format=raw,snapshot=on,file=$stage/share/OVMF/OVMF_VARS_4M.fd \
  -device qemu-xhci -device usb-kbd -drive file="$image",if=none,id=u,format=raw,snapshot=on \
  -device usb-storage,drive=u -nic none -display none -monitor stdio -no-reboot > "out/$name-vm.log" 2>&1
test -s "out/$name-models.png"
