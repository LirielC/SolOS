#!/usr/bin/env bash
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
base=${SOL_BUILD:-$HOME/solbuild}
mkdir -p "$base"/{stage,seed/models,seed/docs}
cd "$base"
while read -r digest file; do
    name=${file%%_*}
    version=${file#*_}
    version=${version%_*}
    [[ -f $file ]] || apt download "$name=${version//%3a/:}"
    echo "$digest  $file" | sha256sum -c -
    dpkg-deb -x "$file" stage
done < "$src/packages.sha256"
depmod -b stage 6.8.0-151-generic
fetch() {
    [[ -f $1 ]] || curl -fLSs --retry 3 "$2" -o "$1.part"
    [[ -f $1 ]] || mv "$1.part" "$1"
    echo "$3  $1" | sha256sum -c -
}
fetch cpu.tar.gz https://github.com/ggml-org/llama.cpp/releases/download/b13269/llama-b13269-bin-ubuntu-x64.tar.gz b959b714177c61bd86e0bb227c930513e592ca2d27b84b35dbc81bf879e02bd4
tar -xzf cpu.tar.gz
fetch seed/models/test.gguf https://huggingface.co/ggml-org/models/resolve/main/tinyllamas/stories15M-q4_0.gguf 66967fbece6dbe97886593fdbb73589584927e29119ec31f08090732d1861739
