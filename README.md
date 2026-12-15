<div align="center">

# ☀️ SolOS 1.0

**A minimal, air-gapped, bootable USB Linux operating system for local LLM inference.**

Boot any x86-64 UEFI PC directly into a fast, zero-telemetry AI terminal — no host OS, no internet, and no internal disk access required.

[![Release](https://img.shields.io/badge/version-1.0.0-f59e0b?style=flat-square)](https://github.com/LirielC/SolOS/releases)
[![CI](https://github.com/LirielC/SolOS/actions/workflows/ci.yml/badge.svg)](https://github.com/LirielC/SolOS/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue?style=flat-square)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-x86--64%20UEFI-111827?style=flat-square)](#architecture)
[![Offline](https://img.shields.io/badge/network-100%25%20offline-16a34a?style=flat-square)](SECURITY.md)

</div>

---

## Preview

<p align="center">
  <img src="docs/images/solos-dashboard.png" alt="SolOS TUI Dashboard with live hardware telemetry" width="88%" />
</p>

<details>
<summary>More screenshots (Model Switcher &amp; Console Boot)</summary>

<p align="center">
  <img src="docs/images/solos-models.png" alt="SolOS Model Switcher (F2)" width="48%" />
  <img src="docs/images/solos-console.png" alt="SolOS Boot Ready Console" width="48%" />
</p>

</details>

---

## Key Features

- **Single-File UEFI Boot (UKI):** Boots directly from `EFI/BOOT/BOOTX64.EFI` into RAM with BusyBox, Python 3.12, and `llama.cpp` — no desktop environment, no systemd daemons, no swap, no SSH, no DHCP.
- **Live Streaming TUI & Hardware Monitor:** Real-time token streaming (SSE) paired with a 1 Hz sidebar tracking GPU utilization, VRAM, temperature, power draw (NVML), CPU load, RAM, and USB I/O.
- **Automatic VRAM Management (`/camadas auto`):** Parses GGUF metadata natively to estimate optimal GPU layer offloading and automatically steps down layers if CUDA runs out of memory (OOM fallback).
- **2-Phase Hardware Autotuning (`/autotune`):** Automatically benchmarks GPU layer counts and CPU thread counts for your exact hardware, then saves and applies the fastest profile (`tok/s` + `TTFT`) per model in SQLite.
- **Hybrid Semantic RAG + PDF Support:** Combines SQLite FTS5 lexical search with local vector embeddings (`/v1/embeddings`) via Reciprocal Rank Fusion (RRF), smart paragraph chunking, and built-in pure-Python PDF extraction (up to 32 MiB/file).
- **Multi-Partition `SOL_MODELS` Support:** Drop large GGUF models (7B–32B+, including multi-part shards) onto an optional exFAT `SOL_MODELS` partition (`sd*3`) mounted read-only at `/models`.
- **Custom Minimal Kernel (`kernel/solos.config`):** Reproducible Linux 6.8 Kconfig fragment that strips out ATA, NVMe, Ethernet, Wi-Fi, Bluetooth, audio, and swap at compile time.
- **Bilingual Ready:** Automatic Portuguese / English reply handling (`/idioma auto|pt|en`) with full UTF-8 and ABNT2 keyboard support.

---

## Download & Quickstart

### Option 1 — Prebuilt Open-Source CPU Image (GitHub Releases)

For 1-click open-source testing on any x86-64 UEFI machine (no proprietary binaries):

1. Download `SolOS-1.0-cpu.img` and `SHA256SUMS-1.0-cpu` from [GitHub Releases](https://github.com/LirielC/SolOS/releases).
2. Flash it to any USB drive on Windows (PowerShell as Administrator):

```powershell
.\scripts\install-usb.ps1 -ListOnly
.\scripts\install-usb.ps1 -DiskNumber <N> -ImagePath .\SolOS-1.0-cpu.img -ConfirmErase -CreateModelsPartition
```

3. Copy any `.gguf` model (e.g., `qwen3-8b-q4_k_m.gguf`) into the root of the newly created **`SOL_MODELS`** drive, reboot, and select the USB drive in your UEFI boot menu.

---

### Option 2 — NVIDIA CUDA Image (1-Command Local Build)

Because NVIDIA's userspace CUDA libraries and GSP firmware are proprietary, SolOS does **not** redistribute NVIDIA binaries. Instead, you can build a verified CUDA image locally in one command — packages are downloaded directly from official Ubuntu/NVIDIA sources with SHA-256 verification.

#### Using Docker (Windows / Linux / macOS)

```bash
docker build -t solos-builder .
docker run --rm -e PROFILE=cuda -v "$PWD/out:/src/out" solos-builder
```

#### Directly on Ubuntu 24.04 or WSL2

```bash
bash prepare.sh
bash model.sh qwen2.5-0.5b   # or: bash model.sh qwen3-8b
PROFILE=cuda bash scripts/release.sh
```

The verified image and EFI binary are written to `out/SolOS-1.0-cuda.img`, `out/SolOS-1.0-cuda.efi`, and `out/SHA256SUMS-1.0-cuda`.

#### Optional: Build with Custom Minimal Kernel (SolOS 0.6+)

```bash
bash kernel.sh
KERNEL=6.8.12-solos INITRD_COMP=zstd RUNTIME="$HOME/solbuild/llama-b13269" SEED="$HOME/solbuild/chat" DATA_MIB=1024 bash build.sh
```

---

## Benchmarks

Measured locally on **AMD Ryzen 5 5500 + NVIDIA RTX 4060 (8 GB VRAM)** with `ctx=8192`, `6 threads`, `llama.cpp b13269` (CUDA):

### Model Throughput

| Model | Quantization | Size | Backend | GPU Layers | Cold / Warm Load | Generation Speed |
|---|---|---|---|---:|---:|---:|
| **Qwen3 8B** | `Q4_K_M` | 4.9 GiB | CUDA | `37 / 37` | 11.3 s / 3.09 s | **43.2 – 46.0 tok/s** |
| **Qwen2.5 0.5B Instruct** | `Q4_K_M` | 469 MiB | CUDA | `25 / 25` | 1.68 s | **283.7 – 331.2 tok/s** |

### Hardware Monitor Overhead

Median of 5 generations per round after warmup (`Qwen2.5 0.5B`, `24/25` CUDA layers, `ctx=8192`):

| Round | Monitor Hidden (`tok/s`) | Monitor Visible (`tok/s`) |
|---|---:|---:|
| Round 1 | 321.63 | 322.51 |
| Round 2 | 315.72 | 322.98 |
| Round 3 | 315.86 | 299.95 |

- Isolated telemetry collector footprint (20 s sample): **0.118% of 1 CPU core** and **51 MiB peak RSS** (Python + NVML).

---

## Architecture

```mermaid
flowchart LR
    UEFI["UEFI Firmware<br/>BOOTX64.EFI (UKI)"] --> INIT["Minimal Linux + BusyBox /init<br/>(RAM rootfs, loopback only)"]
    INIT --> DATA["Partition 2: SOL_DATA (ext4)<br/>SQLite history, FTS5 + vectors, docs"]
    INIT --> MODELS["Partition 3: SOL_MODELS (exFAT, ro)<br/>Large GGUF models (e.g. Qwen3 8B)"]
    INIT --> APP["SolOS TUI (Python 3.12, UID 1000)<br/>Dashboard · NVML Monitor · Auto VRAM · Autotune"]
    APP <-->|"127.0.0.1:8080<br/>Bearer 256-bit key"| LLAMA["llama-server (C++/CUDA)<br/>/v1/chat/completions · /v1/embeddings"]
    MODELS --> LLAMA
    DATA --> APP
```

### USB Partition Layout (GPT)

| # | Label | Filesystem | Mount | Purpose |
|---|---|---|---|---|
| 1 | `ESP` | FAT32 | *(boot only)* | Unified Kernel Image (`EFI/BOOT/BOOTX64.EFI`) |
| 2 | `SOL_DATA` | ext4 | `/data` (`nodev,nosuid,noexec`) | Persistent SQLite DB, RAG docs, compact models |
| 3 | `SOL_MODELS` *(optional)* | exFAT | `/models` (`ro,nodev,nosuid,noexec`) | Large GGUF models (easily editable from Windows/macOS/Linux) |

---

## Controls & Commands

| Shortcut | Command | Action |
|---|---|---|
| `F1` | `/ajuda` | Show help overlay (`Esc` closes overlays or cancels generation) |
| `F2` | `/modelos` · `/usar N` | List detected GGUF models with sizes and switch active model |
| `F3` | `/monitor` | Toggle real-time hardware sidebar (saved across reboots) |
| `F4` | `/benchmark` · `/autotune` · `/resultados` | Run benchmarks, 2-phase autotuning (`rapido`/`completo`), view history |
| `F5` | `/docs` · `/indexar` · `/rag` | Manage local documents (`.txt`, `.md`, `.py`, `.csv`, `.json`, `.log`, `.pdf`) and hybrid RAG |
| `F6` | `/config` · `/camadas auto` · `/tema` | Inspect profile, enable Auto VRAM, switch `ambar`/`mono` theme or `tui`/`classic` mode |
| `PgUp/PgDn` | — | Scroll conversation history |
| `F10` | `/sair` | Sync filesystems and cleanly power off the machine |

---

## Roadmap

| Version | Milestone | Status |
|---|---|---|
| **SolOS 0.1** | UEFI bootable image & offline AI terminal | ✅ Implemented |
| **SolOS 0.2 / 0.2.1** | TUI dashboard, SSE streaming, NVML monitor, ABNT2, `SOL_MODELS` | ✅ Implemented |
| **SolOS 0.3** | Automatic VRAM management (`/camadas auto`) & OOM fallback | ✅ Implemented |
| **SolOS 0.4** | 2-phase hardware autotuning (`/autotune`) & SQLite benchmarks | ✅ Implemented |
| **SolOS 0.5** | Large/multi-part GGUF support & hybrid semantic RAG + PDF | ✅ Implemented |
| **SolOS 0.6** | Custom minimal Linux kernel config (`kernel/solos.config`) & `zstd` initrd | ✅ Implemented |
| **SolOS 1.0** | Stable distributable release, universal USB installer, Docker & CI | ✅ Implemented |

---

## Security & Isolation

SolOS is built for offline privacy and minimal attack surface:

- **Air-gapped by design:** only `lo` (`127.0.0.1`) is brought up; no network card drivers are included in the custom kernel.
- **Per-boot API authentication:** `llama-server` uses a random 256-bit bearer token on localhost with proxy and HTTP redirect blocking.
- **Unprivileged execution:** drops privileges via `setpriv --reuid=1000 --regid=1000 --clear-groups --no-new-privs` and `umask 0077`.
- **Internal drive isolation:** AHCI/NVMe drivers are excluded from the initramfs and `init` only mounts verified USB-bus partitions matching the embedded UUID.

Please review [SECURITY.md](SECURITY.md) for the full threat model, known limitations (unsigned EFI / Secure Boot, cleartext local SQLite), and vulnerability reporting instructions.

---

## Development & Testing

```bash
python3 -m unittest discover -v
bash kernel.sh --check-only
```

All **39 unit tests** run cleanly on both Windows and Linux with zero external Python dependencies.

---

## Credits & License

- **SolOS** original code is licensed under the **[MIT License](LICENSE)**.
- Built on top of outstanding open-source projects: **[llama.cpp](https://github.com/ggml-org/llama.cpp)**, **[Linux](https://www.kernel.org/)**, **[BusyBox](https://busybox.net/)**, **[Python](https://www.python.org/)**, **[SQLite/FTS5](https://www.sqlite.org/)**, **[systemd-boot](https://systemd.io/)**, and **[Qwen](https://huggingface.co/Qwen)** models.
- See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for complete upstream attribution and redistribution terms (including NVIDIA CUDA components).
