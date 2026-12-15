# SolOS 1.0 · Validation Guide

## Automated Verification

Run from the repository root (Ubuntu 24.04 / WSL2 or Windows for unit tests):

```bash
python3 -m unittest discover -v
bash kernel.sh --check-only
```

### Bilingual Model Quality Check

Run against the exact GGUF and layer configuration used on the USB. Results are JSONL and
do not touch the user's chat database:

```bash
python3 scripts/evaluate_chat.py /models/qwen3-8b-q4_k_m.gguf --layers auto --require-cuda --output out/qwen3-evaluation.jsonl
```

The eight fixed cases cover Portuguese and English greetings, a short factual answer, arithmetic,
Portuguese accent and code handling, and safe-division code in English. Compare runs with the same model and settings. Review answer accuracy,
conciseness, accent preservation, and code behavior manually; the `language_match` field checks
only language routing, not whether the model's answer is good.

### Qwen3 8B workloads

Select Qwen3 8B in F2, then choose the Qwen3 8B benchmark in F4 (or run
`/benchmark qwen3`). It measures one reload with the active profile and reports
median time to first token and generation speed from three samples per workload
after a warm-up. The reload includes server startup and loading with the current
filesystem cache. It is not a cold USB read. The document case uses a fixed local
fixture and lexical retrieval. Its TTFT starts at the inference request, after
retrieval. Review the saved results with `/resultados`.

F4 also offers two Qwen3 8B comparisons:

- `/benchmark contexto` uses the same prompt at 4096 and 8192 tokens with Flash
  Attention and KV Q8 requested. It reports actual context, backend, GPU layers,
  VRAM after loading and median TTFT and tok/s over three samples after warm-up.
  The chat profile is restored afterward. If GPU placement changes between runs,
  the difference includes the effect of offload as well as context size.
- `/benchmark carga` compares the automatic load at this USB boot with a reload
  of the same model and profile. It measures server startup through readiness,
  not full UEFI boot time or isolated USB throughput. It leaves the filesystem
  cache intact and flags changes in the actual backend, layers or context.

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

- **Unit tests:** 52 Python tests and 12 Rust tests in the workspace.
- **RAG verification:** lexical FTS5 + semantic hybrid (RRF) and pure-Python PDF extraction verified in unit tests and local integration runs.
- **Monitor collector overhead (20 s isolated sample):** 0.118% of one CPU core, 51 MiB peak RSS (Python + NVML).
- **Qwen3 8B Q4_K_M (`37/37` CUDA layers):** 43.2 – 46.0 tok/s (3.09 s warm load, 11.3 s cold load).
- **Qwen2.5 0.5B Instruct Q4_K_M (`25/25` CUDA layers):** 283.7 – 331.2 tok/s (1.68 s load).

These are historical reference measurements. They do not establish that the currently attached
USB image or the current host still reproduces them. Record current CUDA validation separately.

## Rust Workspace Status and Decision

Keep the Rust crates as standalone prototypes for now. The booted chat remains the Python
runtime (`sol.py` → `solos.app` → `solos.engine`); the release build does not compile or launch
the Rust TUI, and the Rust TUI does not call llama.cpp. The GGUF loader, RAG helpers, and
hardware parsers duplicate or demonstrate pieces already used by Python rather than replacing
them. `sol-sync` currently validates a URL/path and prepares local-file metadata; it does not
transfer files.

Do not migrate runtime components until a specific Python bottleneck is measured on the target
hardware and a Rust replacement demonstrates equivalent behavior plus a repeatable improvement.
This avoids maintaining two chat implementations without a demonstrated performance benefit.

## Current CUDA and Model Check (2026-12-15)

Validated in WSL2 with the RTX 4060 visible (8,188 MiB) and NVIDIA driver 621.01. The eight-case
JSONL evaluation used temperature 0, seed 42, `ctx=8192`, and automatic VRAM placement:

- Qwen3 8B Q4_K_M ran with **37/37 CUDA layers**. Portuguese/English routing, accents, factual
  answer, arithmetic, and Python examples were manually reviewed. Tightening the system prompt
  removed unsolicited album details from the Taylor Swift answer while retaining the other
  observed behaviors. Before/after records are in `out/qwen3-quality-before.jsonl` and
  `out/qwen3-quality-after.jsonl`.
- Qwen2.5 0.5B Q4_K_M ran with **25/25 CUDA layers**. It followed the requested language and
  answered greetings, capital, and arithmetic, but incorrectly described Taylor Swift as British
  and returned a weaker Portuguese division example. The prompt cannot reliably correct this
  small model's factual limitations. Its record is in `out/qwen25-quality-after.jsonl`.
- `scripts/release.sh` built `out/SolOS-1.0-cuda.img`; SHA-256 is recorded in
  `out/SHA256SUMS-1.0-cuda`. `sfdisk --verify` passed and the image contains a valid GPT with
  EFI and SOL_DATA partitions.

QEMU is not installed in this WSL instance, so this image has not been boot-tested in QEMU or
physically. The connected ADATA USB was left untouched; flashing would erase its existing model
partition. Physical boot and CUDA inference from the newly built image remain the final validation.

| Round (`24/25` CUDA layers, median of 5 runs) | Monitor Hidden (`tok/s`) | Monitor Visible (`tok/s`) |
|---|---:|---:|
| 1 | 321.63 | 322.51 |
| 2 | 315.72 | 322.98 |
| 3 | 315.86 | 299.95 |

## Physical Boot Checklist

### Updating an existing USB on Windows

Use Windows PowerShell 5.1 or newer as administrator. Inspect the selected USB disk first.

```powershell
.\scripts\update-usb.ps1 -DiskNumber <N>
```

Build the CUDA release under Linux/WSL with the reported `DataUuid`, using
`DATA_UUID=<uuid> PROFILE=cuda bash scripts/release.sh`. The build emits a matching EFI
manifest. Use an existing backup directory on a fixed local drive.

```powershell
.\scripts\update-usb.ps1 -DiskNumber <N> -EfiPath out/SolOS-1.0-cuda.efi -ManifestPath out/SolOS-1.0-cuda.efi.json -BackupRoot C:\SolOSBackups -WhatIf
```

Remove `-WhatIf` to write the verified EFI. Keep the backup directory printed by the updater.
If a write is interrupted or the new EFI fails to boot, restore the previous file with
`update-usb.ps1 -DiskNumber <N> -RestoreFrom <backup-directory>`. The updater replaces
only `EFI\BOOT\BOOTX64.EFI` and retains the existing data and model partitions.

### Checks after boot

After booting from your USB drive via the UEFI boot menu:

1. Confirm the header shows `SolOS 1.0.0 / OFFLINE / CUDA` (or `CPU`) and your active `.gguf` model.
2. Run `/modelos` (`F2`) to verify models on both `SOL_DATA` and `SOL_MODELS`.
3. Run `/gpu`, `/status`, and `/stats` after generating a reply.
4. Optionally run `/autotune rapido` or `/benchmark monitor` to tune for your hardware.
5. Press `F10` → `S` to sync filesystems and power off cleanly.
