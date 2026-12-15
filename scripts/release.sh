#!/usr/bin/env bash
# SolOS 1.0 · Reproducible release builder & validato
# Usage: PROFILE=cpu bash scripts/release.sh   (or PROFILE=cuda)
set -euo pipefail

src=$(cd "$(dirname "$0")/.." && pwd)
cd "$src"
mkdir -p out

profile=${PROFILE:-cpu}
base=${SOL_BUILD:-$HOME/solbuild}

echo "==> 1. Running unit test suite"
python3 -m unittest discover -v

echo "==> 2. Validating custom kernel configuration"
bash kernel.sh --check-only

echo "==> 3. Building SolOS 1.0 ($profile)"
if [[ $profile == "cuda" ]]; then
    img=$(bash cuda.sh | tail -n 1)
else
    img=$(RUNTIME="$base/llama-b13269" SEED="${SEED:-$base/chat}" DATA_MIB="${DATA_MIB:-1024}" bash build.sh | tail -n 1)
fi
work=$(dirname "$img")

cp "$img" "out/SolOS-1.0-${profile}.img"
cp "$work/BOOTX64.EFI" "out/SolOS-1.0-${profile}.efi"
cp "$work/BOOTX64.EFI.json" "out/SolOS-1.0-${profile}.efi.json"
sha256sum "out/SolOS-1.0-${profile}.img" "out/SolOS-1.0-${profile}.efi" | tee "out/SHA256SUMS-1.0-${profile}"
echo "SolOS 1.0 ($profile) release ready in out/"
