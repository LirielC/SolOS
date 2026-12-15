#!/usr/bin/env bash
# SolOS 2.0 · Open-Source Vulkan GPU Profile (AMD Radeon / Intel Arc / iGPUs)
set -euo pipefail

src=$(cd "$(dirname "$0")" && pwd)
base=${SOL_BUILD:-$HOME/solbuild}
mkdir -p "$base/vulkan"
cd "$base/vulkan"

release=${LLAMA_VULKAN_URL:-https://github.com/ggml-org/llama.cpp/releases/download/b13269/llama-b13269-bin-ubuntu-vulkan-x64.tar.gz}
[[ -f llama-vulkan.tgz ]] || curl -fLsS --retry 3 -C - "$release" -o llama-vulkan.tgz.part
[[ -f llama-vulkan.tgz ]] || mv llama-vulkan.tgz.part llama-vulkan.tgz

mkdir -p runtime
tar -xzf llama-vulkan.tgz -C runtime --strip-components=1

export RUNTIME="$PWD/runtime"
export EXTRA_MODULES="${EXTRA_MODULES:-amdgpu i915}"
export ESP_MIB=${ESP_MIB:-512}
export SEED=${SEED:-$base/chat}
bash "$src/build.sh"
