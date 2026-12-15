# Third-Party Licenses & Credits

SolOS original source code is licensed under the **MIT License** (see [LICENSE](LICENSE)).

When building or redistributing SolOS bootable images, the following upstream open-source and third-party components are used:

| Component | Purpose | License | Source |
|---|---|---|---|
| **Linux Kernel** | Minimal x86_64 OS kernel | GPL-2.0 | [kernel.org](https://www.kernel.org/) / [Ubuntu Kernel](https://ubuntu.com/) |
| **BusyBox** | Minimal init & POSIX utilities | GPL-2.0 | [busybox.net](https://busybox.net/) |
| **systemd-boot (`linuxx64.efi.stub`)** | Unified Kernel Image (UKI) UEFI stub | LGPL-2.1-or-later | [systemd.io](https://systemd.io/) |
| **Python 3.12** | TUI dashboard, SQLite RAG, hardware monitor | PSF-2.0 | [python.org](https://www.python.org/) |
| **SQLite / FTS5** | Local history, settings, lexical & vector storage | Public Domain | [sqlite.org](https://www.sqlite.org/) |
| **llama.cpp (`llama-server`)** | Local GGUF inference & embeddings engine | MIT | [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) |
| **Qwen2.5 / Qwen3 GGUF Models** | Optional offline instruction LLMs (downloaded separately) | Apache-2.0 | [Qwen on Hugging Face](https://huggingface.co/Qwen) |
| **NVIDIA Open Kernel Modules** *(CUDA build only)* | Open-source GPU kernel driver (`nvidia-580-open`) | Dual MIT / GPL-2.0 | [NVIDIA/open-gpu-kernel-modules](https://github.com/NVIDIA/open-gpu-kernel-modules) |
| **NVIDIA CUDA Runtime & GSP Firmware** *(CUDA build only)* | Userspace CUDA/NVML libraries & GPU firmware (fetched directly by user during local build) | Proprietary (NVIDIA CUDA EULA) | [NVIDIA CUDA](https://developer.nvidia.com/cuda-downloads) / Ubuntu repositories |

## Distribution Note

- **CPU Release Images** contain exclusively open-source components and can be distributed directly alongside source/package version references (`packages.sha256`).
- **CUDA Images** are built locally by the user via `cuda.sh` or `Dockerfile`, which downloads official NVIDIA packages directly from upstream Ubuntu/NVIDIA sources under their respective license terms. No proprietary NVIDIA binaries are hosted in this repository.
