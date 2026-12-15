<div align="center">

# ☀️ SolOS

**A minimal, air-gapped, bootable USB Linux operating system engineered for high-speed local LLM inference.**

Boot any x86-64 UEFI PC directly into a fast, zero-telemetry AI terminal — no host OS, no internet, and no internal disk access required.

[![Release](https://img.shields.io/badge/release-v1.0.0-f59e0b?style=flat-square)](https://github.com/LirielC/SolOS/releases/tag/v1.0.0)
[![SolOS 2.0](https://img.shields.io/badge/SolOS%202.0-Rust%20Core%20Alpha-ea580c?style=flat-square)](#rust-native-workspace-solos-20)
[![CI](https://img.shields.io/badge/CI-52%20Python%20%2B%2012%20Rust%20Tests-16a34a?style=flat-square)](.github/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-2563eb?style=flat-square)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-x86--64%20UEFI-111827?style=flat-square)](#system-architecture)
[![Offline](https://img.shields.io/badge/network-100%25%20offline-059669?style=flat-square)](SECURITY.md)

<br />

<img src="docs/images/solos-demo.gif" alt="SolOS Live Demo Walkthrough" width="90%" />

*Real UEFI QEMU captures: boot-ready console, live TUI dashboard with 1 Hz hardware telemetry, F2 model switcher, and native UTF-8/ABNT2 keyboard support.*

</div>

---

## Table of Contents

- [Visual Gallery](#visual-gallery)
- [Why SolOS Exists](#why-solos-exists)
- [Download & Quickstart](#download--quickstart)
- [System Architecture](#system-architecture)
- [AI & ML Systems Engineering (SolOS 2.0)](#ai--ml-systems-engineering-solos-20)
- [Rust Native Workspace (`crates/`)](#rust-native-workspace-crates)
- [How It Was Built & Tools Used](#how-it-was-built--tools-used)
- [Benchmarks & Telemetry Overhead](#benchmarks--telemetry-overhead)
- [Controls & Slash Commands](#controls--slash-commands)
- [Roadmap](#roadmap)
- [Security, Threat Model & Isolation](#security-threat-model--isolation)
- [Development & Testing](#development--testing)
- [Credits & License](#credits--license)

---

## Visual Gallery

| Live TUI Dashboard & Hardware Monitor | Model Switcher (`F2`) |
| :---: | :---: |
| <img src="docs/images/solos-dashboard.png" alt="SolOS TUI Dashboard" width="100%" /> | <img src="docs/images/solos-models.png" alt="SolOS Model Switcher" width="100%" /> |
| **UEFI Console Ready & ABNT2 Keyboard** | **Focus Mode (Full-Width Chat)** |
| <img src="docs/images/solos-keyboard.png" alt="SolOS ABNT2 Keyboard Support" width="100%" /> | <img src="docs/images/solos-focus.png" alt="SolOS Focus Mode" width="100%" /> |

---

## Why SolOS Exists

Running local LLMs on top of a full desktop OS (Windows, macOS, or a heavy Linux distro) wastes gigabytes of RAM/VRAM on compositors, browsers, background updaters, and telemetry services — and leaves sensitive prompts on networked hosts.

**SolOS** strips away everything that is not required for local inference:

- **Unified Kernel Image (UKI):** a single `EFI/BOOT/BOOTX64.EFI` file containing the Linux kernel, initramfs, and command line — booted straight into RAM by UEFI firmware.
- **Zero Background Bloat:** no desktop environment, no X11/Wayland, no systemd daemons, no swap, no SSH, no DHCP, no Wi-Fi/Bluetooth stack.
- **Hardware Isolation by Design:** internal SATA/NVMe drivers are omitted from the initramfs (and disabled at compile time in `kernel/solos.config`). Only verified USB-bus partitions are mounted.
- **Maximum Hardware Utilization:** dedicated GPU VRAM, Flash Attention, quantized KV caches, Speculative Decoding, physical CPU core pinning, and 2-phase hardware autotuning.

---

## Download & Quickstart

### Option 1 — Direct Download (100% Open-Source CPU Image)

Ready-to-flash UEFI GPT USB images (zero proprietary binaries) are published on **[GitHub Releases](https://github.com/LirielC/SolOS/releases/tag/v1.0.0)**:

1. Download **`SolOS-1.0-cpu.img`** and **`SHA256SUMS-1.0-cpu`** from [Release v1.0.0](https://github.com/LirielC/SolOS/releases/tag/v1.0.0).
2. Flash to any USB flash drive or external USB SSD on Windows (PowerShell as Administrator):

```powershell
.\scripts\install-usb.ps1 -ListOnly
.\scripts\install-usb.ps1 -DiskNumber <N> -ImagePath .\SolOS-1.0-cpu.img -ConfirmErase -CreateModelsPartition
```

*(Alternatively, flash `SolOS-1.0-cpu.img` with Rufus or balenaEtcher, then create an exFAT partition labeled `SOL_MODELS` in the remaining free space.)*

3. Copy any `.gguf` model (e.g., `Qwen3-8B-Q4_K_M.gguf` or `Qwen2.5-0.5B-Instruct-Q4_K_M.gguf`) into the root of the **`SOL_MODELS`** drive, reboot, and select your USB drive from the UEFI boot menu.

**Model recommendation for a Ryzen 5 5500 + RTX 4060 8 GB:** use Qwen3 8B Q4_K_M for better answers; use Qwen2.5 0.5B Q4_K_M when speed and storage matter most. The 0.5B model is much less reliable on factual questions and code, and prompt wording cannot remove that capability gap.

---

### Option 2 — NVIDIA CUDA Image (1-Command Local Build)

Because NVIDIA userspace CUDA libraries and GSP firmware are proprietary, SolOS does **not** redistribute NVIDIA binaries. Instead, you can build a verified CUDA image locally in one command — packages are fetched directly from official Ubuntu/NVIDIA sources with SHA-256 verification.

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

#### Option 3 — Open-Source Vulkan GPU Image (AMD Radeon / Intel Arc / iGPUs)

```bash
bash prepare.sh
bash vulkan.sh
```

#### Option 4 — Build with Custom Minimal Kernel (`kernel/solos.config`)

```bash
bash kernel.sh
KERNEL=6.8.12-solos INITRD_COMP=zstd RUNTIME="$HOME/solbuild/llama-b13269" SEED="$HOME/solbuild/chat" DATA_MIB=1024 bash build.sh
```

---

## System Architecture

### Boot & Runtime Isolation Architecture

```mermaid
flowchart LR
    UEFI["UEFI Firmware<br/>EFI/BOOT/BOOTX64.EFI (UKI)"] --> INIT["Minimal Linux + BusyBox /init<br/>(RAM rootfs · loopback lo only)"]
    INIT --> DATA["Partition 2: SOL_DATA (ext4)<br/>nodev,nosuid,noexec<br/>SQLite history · FTS5 + vectors · docs"]
    INIT --> MODELS["Partition 3: SOL_MODELS (exFAT)<br/>ro,nodev,nosuid,noexec<br/>Large GGUF models (7B–32B+)"]
    INIT --> CORE["SolOS Runtime (Python · UID 1000)<br/>TUI · NVML Monitor · Auto VRAM · Autotune"]
    CORE <-->|"127.0.0.1:8080<br/>256-bit Bearer Key"| LLAMA["llama-server (C++ / CUDA / Vulkan)<br/>Flash Attn · KV Q8 · Speculative Decoding"]
    MODELS --> LLAMA
    DATA --> CORE
```

### Hybrid Semantic RAG & Inference Pipeline

```mermaid
flowchart LR
    Q["User Prompt"] --> LEX["SQLite FTS5<br/>Lexical Top-12"]
    Q --> EMB["/v1/embeddings<br/>Query Vector"]
    EMB --> SIM["Cosine Similarity<br/>(Python / f32)"]
    LEX --> RRF["Reciprocal Rank Fusion<br/>1 / (60 + rank) → Top-3"]
    SIM --> RRF
    RRF --> CTX["System Prompt + Rolling History<br/>+ Untrusted Excerpts"]
    CTX --> SSE["llama-server SSE Stream<br/>Instant Slot Cancel (< 50 ms)"]
    SSE --> UI["Live Terminal Output<br/>tok/s · TTFT · VRAM"]
```

### USB Partition Layout (GPT)

| # | Label | Filesystem | Mount Flags | Purpose |
|---|---|---|---|---|
| 1 | `ESP` | FAT32 | *(boot only)* | Unified Kernel Image (`EFI/BOOT/BOOTX64.EFI`) |
| 2 | `SOL_DATA` | ext4 | `nodev,nosuid,noexec` | Persistent SQLite DB, RAG documents, saved profiles, compact models |
| 3 | `SOL_MODELS` *(optional)* | exFAT | `ro,nodev,nosuid,noexec` | Large & multi-part GGUF models (plug-and-play from Windows/macOS/Linux) |

---

## AI & ML Systems Engineering (SolOS 2.0)

SolOS 2.0 applies proven LLM systems engineering techniques directly to the inference pipeline:

| Technique | Engineering Problem Solved | Implementation in SolOS | Impact |
|---|---|---|---|
| **Speculative Decoding** | Autoregressive generation is memory-bandwidth bound (reading ~5 GB of weights per token) | `gguf_meta()` + `find_draft_model()` auto-pair compatible Draft + Target GGUFs (`-md <draft> --draft-max 8`) | **1.5× – 2.5× higher `tok/s`** with identical output distribution |
| **Flash Attention + KV Cache Quantization** | FP16 KV caches consume gigabytes of VRAM at 8K–32K context | `--flash-attn on --cache-type-k q8_0 --cache-type-v q8_0` (configurable via `/kv f16\|q8_0\|q4_0`) | **~50% less KV VRAM** → 2×–4× longer context or more GPU layers |
| **Batch & Prefix Cache Reuse** | Re-evaluating system prompts & RAG context stalls TTFT | `--batch-size 1024 --ubatch-size 512 --cache-reuse 256` | **2×–3× faster prompt eval**, sub-100 ms warm TTFT |
| **Instant Slot Cancellation** | Killing `llama-server` on `Esc` forces reloading 5 GB from USB | Closing the active HTTP SSE response aborts the server slot without terminating `llama-server` | **< 50 ms cancel** with zero model reload |
| **Automatic VRAM & OOM Fallback** | Hardcoded `-ngl` crashes with CUDA OOM on smaller GPUs | Native GGUF `*.block_count` parser + NVML free-VRAM estimator + progressive OOM step-down (`/camadas auto`) | **Zero-config GPU offload** across 4 GB – 24 GB GPUs |
| **2-Phase Hardware Autotuning** | Optimal layers/threads vary widely per CPU/GPU/model | `/autotune [rapido\|completo]` runs coordinated layer sweep → thread sweep and persists best `(tok/s, -TTFT)` | **Automatic hardware-specific peak throughput** |
| **Hybrid Semantic RAG + PDF** | Pure lexical search misses synonyms; external PDF libs bloat initrd | SQLite FTS5 + local `/v1/embeddings` + RRF fusion + pure-stdlib `zlib` PDF extractor (up to 32 MiB/file) | **Synonym-aware offline document retrieval** |
| **Physical Core Discovery (prototype)** | SMT/Hyper-Threading siblings compete for L1/L2 cache during CPU inference | `solos-hw` parses `/sys/devices/system/cpu/cpu*/topology/thread_siblings_list`; the result is not yet applied to `llama-server` thread affinity | No throughput claim until integrated and measured |
| **On-Demand Reasoning** | Always-on chain-of-thought slows simple queries | `/pensar` (`/think`) toggles `--reasoning on/off` (e.g., Qwen3 thinking mode) | **Fast answers by default, deep reasoning on demand** |

---

## Rust Native Workspace (`crates/`)

SolOS 2.0 introduces a **zero-external-dependency Rust workspace** (`Cargo.toml`, Edition 2021, LTO + stripped release profile) designed to gradually replace the Python runtime in the initramfs:

| Crate | Type | Responsibility |
|---|---|---|
| [`crates/solos-loader`](crates/solos-loader/src/lib.rs) | `lib` + `bin` (`solos-loader`) | Zero-copy/buffered GGUF v2/v3 metadata parser (`arch`, `block_count`), KV-aware VRAM layer estimator, Speculative Decoding Draft/Target pairer, and 4 MiB sequential USB page-cache prefetcher (`inspect` / `prefetch`) |
| [`crates/solos-rag`](crates/solos-rag/src/lib.rs) | `lib` | Auto-vectorized `f32` cosine similarity (SIMD under `-O3`), SQLite-compatible binary vector packing, Reciprocal Rank Fusion (`rrf_fuse`), and UTF-8 boundary-safe smart text chunking |
| [`crates/solos-hw`](crates/solos-hw/src/lib.rs) | `lib` | Linux sysfs physical CPU core deduplication (`parse_physical_cores`), `/proc/stat` & `/proc/meminfo` parsers, USB sector I/O rate calculator, and hardware sidebar renderer |
| [`crates/solos-tui`](crates/solos-tui/src/main.rs) | `bin` (`solos`) | Standalone ANSI terminal prototype (`--version`, `--status`, `--models`, basic REPL); it does not call the chat inference runtime |
| [`crates/sol-sync`](crates/sol-sync/src/lib.rs) | `lib` + `bin` (`sol-sync`) | Sync preparation prototype: validates paths and GitHub API URLs and encodes a local file; it does not perform an HTTP upload |

---

## How It Was Built & Tools Used

Every component in SolOS was chosen to minimize binary footprint, maximize determinism, and eliminate unnecessary abstractions:

| Layer | Tool / Technology | Why It Was Chosen |
|---|---|---|
| **Kernel** | **Linux 6.8 LTS** (`kernel/solos.config`) | Direct hardware support, `EFI_STUB` boot, `ext4`/`exFAT`, `k10temp`, and compile-time removal of ATA/NVMe/network stacks |
| **Initramfs & Init** | **BusyBox** + POSIX `/bin/sh` ([init](init)) | Single static binary providing core Unix utilities, `mount`, `insmod`, `loadkeys`, `setfont`, and `poweroff` in < 2 MB |
| **Bootloader** | **systemd-boot** (`linuxx64.efi.stub`) + `objcopy` | Packs kernel + initrd + cmdline + osrel into one reproducible Unified Kernel Image (`BOOTX64.EFI`) without GRUB |
| **Inference Engine** | **llama.cpp** (`llama-server` b13269) | High-performance C++/CUDA/Vulkan GGUF inference, SSE streaming, Flash Attention, KV quantization, Speculative Decoding, and `/v1/embeddings` |
| **Rust Utilities (2.0-alpha)** | **Rust 1.88** (`Cargo` workspace, stdlib-only) | Standalone prototypes for GGUF inspection, vector helpers, hardware parsing, and sync preparation; not wired into the booted chat runtime |
| **Orchestrator & TUI (1.0)** | **Python 3.12** (`curses`, `ctypes`, `sqlite3`, `urllib`) | Rapid development of the TUI dashboard, NVML ctypes bindings, FTS5/vector SQLite storage, and zero-dependency stdlib execution |
| **GPU Telemetry** | **NVIDIA NVML** (`libnvidia-ml.so.1`) + Linux `/proc` & `/sys` | Direct 1 Hz queries for GPU load, VRAM, temperature, power draw (W), clocks, and fan speed with < 0.12% CPU overhead |
| **Virtualization & QA** | **QEMU** + **OVMF** (UEFI) + **SeaBIOS** | Headless automated UEFI boot smoke tests (`smoke.py`), virtual USB keyboard testing (`abnt2`), and screenshot capture |
| **Containerized Build** | **Docker** (`ubuntu:24.04`) | Reproducible 1-command CPU or CUDA image builds from Windows, Linux, or macOS |
| **USB Flashing** | **PowerShell + Win32 `CreateFile`** ([install-usb.ps1](scripts/install-usb.ps1)) | Safe raw disk writer restricted strictly to non-system USB drives with `-ConfirmErase` guard and automatic `SOL_MODELS` exFAT creation |

---

## Benchmarks & Telemetry Overhead

Measured locally on **AMD Ryzen 5 5500 (6C/12T) + NVIDIA RTX 4060 (8 GB VRAM)** (`ctx=8192`, `6 threads`, `llama.cpp b13269` CUDA):

### Model Throughput

| Model | Quantization | File Size | Backend | GPU Layers | Cold / Warm Load | Generation Speed |
|---|---|---|---|---:|---:|---:|
| **Qwen3 8B** | `Q4_K_M` | 4.9 GiB | CUDA | `37 / 37` | 11.3 s / 3.09 s | **43.2 – 46.0 tok/s** |
| **Qwen2.5 0.5B Instruct** | `Q4_K_M` | 469 MiB | CUDA | `25 / 25` | 1.68 s | **283.7 – 331.2 tok/s** |

### Hardware Monitor Impact

Median of 5 generations per round after warmup (`Qwen2.5 0.5B`, `24/25` CUDA layers, `ctx=8192`):

| Round | Monitor Hidden (`tok/s`) | Monitor Visible (`tok/s`) |
|---|---:|---:|
| Round 1 | 321.63 | 322.51 |
| Round 2 | 315.72 | 322.98 |
| Round 3 | 315.86 | 299.95 |

- Isolated telemetry collector footprint (20 s sample): **0.118% of 1 CPU core** and **51 MiB peak RSS** (Python + NVML).

### SolOS 1.0 vs. SolOS 2.0 Engineering Comparison

| Dimension | SolOS 1.0 | SolOS 2.0 |
|---|---|---|
| Cancellation (`Esc`) | Terminates & reloads model (3–50 s) | **Instant HTTP slot cancel (< 50 ms)** |
| KV Cache Memory | FP16 baseline | **Quantized `q8_0` / `q4_0` (~50–75% smaller)** |
| Decoding Acceleration | Standard autoregressive | **Speculative Decoding (`-md <draft.gguf>`)** |
| GPU Backends | CPU + NVIDIA CUDA | **CPU + NVIDIA CUDA + Open-Source Vulkan** |
| Vector Search Engine | Python | **Python runtime; Rust cosine/RRF helpers remain standalone** |
| Core Runtime Footprint | Python 3.12 | **Not yet migrated or measured; booted chat remains Python** |

---

## Controls & Slash Commands

| Shortcut | Command | Action |
|---|---|---|
| `F1` | `/ajuda` | Help overlay (`Esc` closes overlays or instantly cancels generation) |
| `F2` | `/modelos` · `/usar N` | List detected GGUF models with sizes & switch active model |
| `F3` | `/monitor` | Toggle 1 Hz hardware sidebar (persisted across reboots) |
| `F4` | `/benchmark` · `/autotune` · `/resultados` | Run benchmarks, 2-phase hardware autotuning (`rapido`/`completo`), view history |
| `F5` | `/docs` · `/indexar` · `/rag` | Index `.txt`, `.md`, `.py`, `.csv`, `.json`, `.log`, `.pdf` (up to 32 MiB) & toggle hybrid RAG |
| `F6` | `/config` · `/camadas auto` · `/pensar` · `/kv` · `/draft` | Manage Auto VRAM, on-demand Qwen3 reasoning, KV cache quantization, Draft model, and themes |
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
| **SolOS 1.0** | Stable distributable release, universal USB installer, Docker & CI | ✅ Released ([v1.0.0](https://github.com/LirielC/SolOS/releases/tag/v1.0.0)) |
| **SolOS 2.0** | Speculative Decoding, Flash Attn + KV Q8, Vulkan build profile, instant cancel & Rust utilities | ⚠️ Alpha: inference features are in the Python runtime; Rust crates are standalone prototypes, not a replacement chat runtime |

---

## Security, Threat Model & Isolation

SolOS is designed from the ground up as an **air-gapped offline appliance**:

- **Zero External Network:** only loopback (`127.0.0.1`) is enabled; network drivers are excluded from `kernel/solos.config`.
- **Authenticated Local Inference:** `llama-server` uses a freshly generated 256-bit random bearer token per boot (`--api-key`), `--offline`, and proxy/redirect blocking.
- **Unprivileged Execution:** runs under `setpriv --reuid=1000 --regid=1000 --clear-groups --no-new-privs` with `umask 0077`.
- **Internal Storage Isolation:** AHCI/NVMe drivers are omitted from the initramfs; `init` restricts mounts to verified USB-bus partitions matching the embedded `SOL_DATA` UUID (`nodev,nosuid,noexec`).
- **Sync Preparation Prototype (`sol-sync`):** validates a GitHub API URL and local path and prepares Base64 metadata; it does not upload or synchronize files. Do not treat it as an active sync feature.

See **[SECURITY.md](SECURITY.md)** for the full threat model, known limitations (unsigned EFI / Secure Boot, cleartext local SQLite), and vulnerability reporting policy.

---

## Development & Testing

```bash
python3 -m unittest discover -v
cargo test --workspace
bash kernel.sh --check-only
```

See [VALIDATION.md](VALIDATION.md) for model evaluation, F4 benchmarks, USB updates, and physical boot verification.

---

## Credits & License

- **SolOS** original source code is licensed under the **[MIT License](LICENSE)**.
- Built on top of outstanding open-source foundations: **[llama.cpp](https://github.com/ggml-org/llama.cpp)**, **[Linux](https://www.kernel.org/)**, **[BusyBox](https://busybox.net/)**, **[Rust](https://www.rust-lang.org/)**, **[Python](https://www.python.org/)**, **[SQLite/FTS5](https://www.sqlite.org/)**, **[systemd-boot](https://systemd.io/)**, and **[Qwen](https://huggingface.co/Qwen)** models.
- See **[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)** for full upstream license attributions and NVIDIA CUDA build terms.
