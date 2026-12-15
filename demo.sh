#!/usr/bin/env bash
set -euo pipefail
base=${SOL_BUILD:-$HOME/solbuild}
export DEMO=1 RUNTIME=$base/llama-b13269 SEED=$base/seed CONSOLE=console=ttyS0,115200
bash "$(dirname "$0")/build.sh"
