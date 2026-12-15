import tempfile
import unittest
from pathlib import Path

import sol
from solos import VERSION
from solos.interface import actions

ROOT = Path(__file__).resolve().parent.parent


class ReleaseTests(unittest.TestCase):
    def test_version_and_menus(self):
        self.assertEqual(VERSION, "1.0.0")
        with tempfile.TemporaryDirectory() as folder:
            app = sol.App(Path(folder))
            title_f4, items_f4 = actions(app, 4)
            self.assertEqual(title_f4, "DESEMPENHO")
            self.assertTrue(any(cmd == "/autotune rapido" for _, cmd in items_f4))
            title_f6, items_f6 = actions(app, 6)
            self.assertEqual(title_f6, "CONFIGURAÇÕES")
            self.assertTrue(any(cmd == "/camadas auto" for _, cmd in items_f6))

    def test_release_and_installer_scripts(self):
        installer = (ROOT / "scripts" / "install-usb.ps1").read_text(encoding="utf-8")
        release = (ROOT / "scripts" / "release.sh").read_text(encoding="utf-8")
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("-ConfirmErase", installer)
        self.assertIn("SOL_MODELS", installer)
        self.assertIn("SolOS-1.0-", release)
        self.assertIn("scripts/release.sh", dockerfile)
