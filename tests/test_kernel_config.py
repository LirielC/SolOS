import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def parse_kconfig(path):
    entries = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        m_off = re.fullmatch(r"#\s+(CONFIG_[A-Z0-9_]+)\s+is not set", s)
        if m_off:
            key = m_off[1]
            if key in entries:
                raise AssertionError(f"Duplicate Kconfig entry: {key}")
            entries[key] = "n"
            continue
        if s.startswith("#"):
            continue
        key, _, val = s.partition("=")
        if key in entries:
            raise AssertionError(f"Duplicate Kconfig entry: {key}")
        entries[key] = val
    return entries


class KernelConfigTests(unittest.TestCase):
    def test_required_features_enabled(self):
        cfg = parse_kconfig(ROOT / "kernel" / "solos.config")
        required = (
            "CONFIG_64BIT",
            "CONFIG_EFI_STUB",
            "CONFIG_BLK_DEV_INITRD",
            "CONFIG_RD_GZIP",
            "CONFIG_RD_ZSTD",
            "CONFIG_MODULES",
            "CONFIG_USB_XHCI_PCI",
            "CONFIG_USB_STORAGE",
            "CONFIG_USB_HID",
            "CONFIG_EXT4_FS",
            "CONFIG_EXFAT_FS",
            "CONFIG_NLS_UTF8",
            "CONFIG_SENSORS_K10TEMP",
            "CONFIG_TMPFS",
            "CONFIG_DEVTMPFS",
            "CONFIG_INET",
        )
        for key in required:
            self.assertEqual(cfg.get(key), "y", f"{key} must be enabled")

    def test_isolation_subsystems_disabled(self):
        cfg = parse_kconfig(ROOT / "kernel" / "solos.config")
        disabled = (
            "CONFIG_ATA",
            "CONFIG_SATA_AHCI",
            "CONFIG_NVME_CORE",
            "CONFIG_BLK_DEV_NVME",
            "CONFIG_NETDEVICES",
            "CONFIG_WLAN",
            "CONFIG_BT",
            "CONFIG_SOUND",
            "CONFIG_SWAP",
        )
        for key in disabled:
            self.assertEqual(cfg.get(key), "n", f"{key} must be disabled for isolation")

    def test_scripts_present_and_support_custom_kernel(self):
        kernel_sh = (ROOT / "kernel.sh").read_text(encoding="utf-8")
        build_sh = (ROOT / "build.sh").read_text(encoding="utf-8")
        self.assertIn("merge_config.sh", kernel_sh)
        self.assertIn("solos.config", kernel_sh)
        self.assertIn("KERNEL_IMAGE", build_sh)
        self.assertIn("INITRD_COMP", build_sh)
