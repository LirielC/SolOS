#!/usr/bin/env bash
# Inputs in a separate staging tree. Never install drivers on the build host.
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
base=${SOL_BUILD:-$HOME/solbuild}
mkdir -p "$base"/{cuda,gpu}
cd "$base/gpu"
check() {
    if [[ ! -f $1 ]] || ! echo "$2  $1" | sha256sum -c --status; then
        curl -fLsS --retry 3 -C - "$3" -o "$1"
    fi
    echo "$2  $1" | sha256sum -c -
}
while read -r digest url; do
    file=${url##*/}
    check "$file" "$digest" "https://snapshot.ubuntu.com/ubuntu/20261201T000000Z/$url"
    dpkg-deb -x "$file" "$base/stage"
done < "$src/gpu.lock"
export KERNEL=6.8.0-151-generic
depmod -b "$base/stage" "$KERNEL"
cd "$base/cuda"
release=https://github.com/ggml-org/llama.cpp/releases/download/b13269
check llama.tgz c28e12ccb2ba29a8f797a269fde6b51bf411c561245f4f285fa4869b58301e36 "$release/llama-b13269-bin-ubuntu-cuda-13.5-x64.tar.gz"
check cudart-llama.tgz 27e8e8ee94e6d39e2b26dfcfe43838c6094b74b52f92b144870d35cc40f5e5a6 "$release/cudart-llama-b13269-bin-ubuntu-cuda-13.5-x64.tar.gz"
export RUNTIME=$PWD/llama-b13269
tar xzf llama.tgz
tar xzf cudart-llama.tgz -C "$RUNTIME" --strip-components=1
export NVIDIA_ROOT=$PWD/overlay
mkdir -p overlay/{lib,usr/local/lib}
cp -a "$base/stage/lib/firmware" overlay/lib/
cp -a "$base/stage/usr/lib/x86_64-linux-gnu"/{libcuda.so*,libnvidia-ml.so*,libnvidia-ptxjitcompiler.so*,libnvidia-nvvm.so*} overlay/usr/local/lib/
export EXTRA_MODULES=nvidia_uvm ESP_MIB=1536
export SEED=${SEED:-$base/seed}
bash "$src/build.sh"
