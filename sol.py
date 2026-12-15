"""Compatibility entry point for the USB and local tests."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from solos.app import App
from solos.database import Memory, clean
from solos.database import files as files
from solos.engine import Engine as Engine
from solos.interface import classic, dashboard


def main():
    os.umask(0o077)
    root = Path(os.getenv("SOL_DATA", "data"))
    for name in ("docs", "models"):
        (root / name).mkdir(parents=True, exist_ok=True)
    db = Memory(root)
    mode = os.getenv("SOL_MODE", db.get("mode", "tui"))
    db.db.close()
    if mode == "tui" and sys.stdin.isatty() and os.getenv("TERM", "dumb") != "dumb":
        try:
            dashboard(root)
            return
        except (ImportError, OSError, RuntimeError) as exc:
            print("Console clássico ·", clean(str(exc)))
    classic(App(root, classic=True))


if __name__ == "__main__":
    main()
