# SolOS 1.0 · Validation Guide

## Automated Verification

Run from the repository root (Ubuntu 24.04 / WSL2 or Windows for unit tests):

```bash
python3 -m unittest discover -v
bash kernel.sh --check-only
```

### QEMU & End-to-End Tests (Ubuntu 24.04 / WSL2)

With `qemu-system-x86`, `seabios`, and `ovmf` installed (and port `8080` free):

```bash
python3 smoke.py out/SolOS-1.0-demo.img
bash scripts/console-test.sh cpu out/SolOS-1.0-cpu.img 80
python3 scripts/terminal-test.py
```

- `smoke.py`: boots a disposable copy twice with no network or host disks, sends a prompt, and verifies SQLite conversation persistence across reboots.
- `scripts/console-test.sh`: boots the CPU image in QEMU with virtual USB keyboard input and captures screenshots (`out/*-start.png`, `*-focus.png`, `*-models.png`).
- `scripts/terminal-test.py`: exercises the Linux PTY TUI with CUDA, cancellation recovery, resize handling, and monitor overhead benchmarks.

## Reference Measurements

Measured on **AMD Ryzen 5 5500 + NVIDIA RTX 4060 (8 GB VRAM)** (`ctx=8192`, `6 threads`, `llama.cpp b13269` CUDA):

- **Unit tests:** 39/39 passing on both Windows and Ubuntu 24.04.
- **RAG verification:** lexical FTS5 + semantic hybrid (RRF) and pure-Python PDF extraction verified in unit tests and local integration runs.
- **Monitor collector overhead (20 s isolated sample):** 0.118% of one CPU core, 51 MiB peak RSS (Python + NVML).
- **Qwen3 8B Q4_K_M (`37/37` CUDA layers):** 43.2 – 46.0 tok/s (3.09 s warm load, 11.3 s cold load).
- **Qwen2.5 0.5B Instruct Q4_K_M (`25/25` CUDA layers):** 283.7 – 331.2 tok/s (1.68 s load).

| Round (`24/25` CUDA layers, median of 5 runs) | Monitor Hidden (`tok/s`) | Monitor Visible (`tok/s`) |
|---|---:|---:|
| 1 | 321.63 | 322.51 |
| 2 | 315.72 | 322.98 |
| 3 | 315.86 | 299.95 |

## Physical Boot Checklist

After booting from your USB drive via the UEFI boot menu:

1. Confirm the header shows `SolOS 1.0.0 / OFFLINE / CUDA` (or `CPU`) and your active `.gguf` model.
2. Run `/modelos` (`F2`) to verify models on both `SOL_DATA` and `SOL_MODELS`.
3. Run `/gpu`, `/status`, and `/stats` after generating a reply.
4. Optionally run `/autotune rapido` or `/benchmark monitor` to tune for your hardware.
5. Press `F10` → `S` to sync filesystems and power off cleanly.
