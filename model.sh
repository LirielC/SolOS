#!/usr/bin/env bash
# Download verified Qwen GGUF models for SolOS.
# Usage: bash model.sh [qwen2.5-0.5b|qwen3-8b]
set -euo pipefail
base=${SOL_BUILD:-$HOME/solbuild}
choice=${1:-qwen2.5-0.5b}
mkdir -p "$base/chat"/{models,docs}
cd "$base/chat/models"

case "$choice" in
    qwen2.5-0.5b)
        file=qwen2.5-0.5b-instruct-q4_k_m.gguf
        url=https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/9217f5db79a29953eb74d5343926648285ec7e67/$file
        sha=74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db
        [[ -f $file ]] || curl -fsSL --retry 3 -C - "$url" -o "$file.part"
        [[ -f $file ]] || mv "$file.part" "$file"
        echo "$sha  $file" | sha256sum -c -
        ;;
    qwen3-8b)
        file=qwen3-8b-q4_k_m.gguf
        url=https://huggingface.co/Qwen/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf
        [[ -f $file ]] || curl -fsSL --retry 3 -C - "$url" -o "$file.part"
        [[ -f $file ]] || mv "$file.part" "$file"
        echo "Downloaded $PWD/$file"
        ;;
    *)
        echo "Usage: bash model.sh [qwen2.5-0.5b|qwen3-8b]" >&2
        exit 1
        ;;
esac
