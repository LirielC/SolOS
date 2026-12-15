# Security Policy

## Supported Versions

| Version | Supported |
|---|---|
| 1.0.x | ✅ Active |
| < 1.0 | ❌ Legacy |

## Security Architecture & Boundaries

SolOS is designed as an **air-gapped, USB-only offline AI terminal**:

- **Zero external networking:** only the loopback interface (`127.0.0.1`) is enabled. No Ethernet, Wi-Fi, Bluetooth, DHCP, or SSH services exist in the runtime image.
- **Authenticated local inference:** `llama-server` binds strictly to `127.0.0.1:8080` with a freshly generated 256-bit random bearer token per boot (`--api-key`), `--offline`, and proxy/redirect blocking in the Python HTTP client.
- **Least privilege:** the UI and inference engine run unprivileged via `setpriv --reuid=1000 --regid=1000 --clear-groups --no-new-privs` with `umask 0077`.
- **Internal disk isolation:** AHCI/NVMe drivers are omitted from the initramfs (and completely disabled in `kernel/solos.config`). The `init` script filters sysfs paths to `*/usb[0-9]*/*` and mounts only verified `SOL_DATA` (matching embedded UUID) and sibling `SOL_MODELS` partitions with `nodev,nosuid,noexec` (and `ro` for `SOL_MODELS`).
- **Supply-chain verification:** build scripts verify SHA-256 checksums for external packages, runtimes, and reference models.

## Known Limitations

- **No Secure Boot signature:** generated `BOOTX64.EFI` binaries are unsigned; Secure Boot must be disabled (or enrolled with your own MOK/PK keys).
- **Cleartext local storage:** conversation history, SQLite indexes, and RAG documents on `SOL_DATA` are stored unencrypted.
- **Prompt injection:** retrieved RAG excerpts are marked as untrusted data in the system prompt, and model output is never executed as shell commands, but LLM prompt-injection resistance is best-effort.
- **Firmware enumeration:** UEFI firmware and the Linux kernel may still enumerate PCI/storage devices during early boot. For high-assurance testing on sensitive machines, disconnect internal drives first.

## Reporting a Vulnerability

If you discover a security vulnerability in SolOS:

1. **Do not** open a public issue with exploit details.
2. Report it privately via GitHub Security Advisories (`Security` → `Report a vulnerability`) on [LirielC/SolOS](https://github.com/LirielC/SolOS/security/advisories).
3. Include steps to reproduce, affected version, and potential impact. We will acknowledge reports promptly and coordinate a fix before public disclosure.
