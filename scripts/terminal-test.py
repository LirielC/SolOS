"""Exercise the real Linux terminal renderer and compare monitor states on a PTY."""

import os
import pty
import select
import sqlite3
import subprocess
import sys
import tempfile
import termios
import time
from pathlib import Path

base = Path(os.getenv("SOL_BUILD", Path.home() / "solbuild"))
rt = base / "cuda/llama-b13269"
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root / "models").symlink_to(base / "chat/models")
    master, slave = pty.openpty()
    termios.tcsetwinsize(slave, (40, 130))
    env = dict(
        os.environ,
        TERM="linux",
        SOL_DATA=tmp,
        PATH=f"{rt}:{os.environ['PATH']}",
        LD_LIBRARY_PATH=f"{rt}:/usr/lib/wsl/lib",
    )
    p = subprocess.Popen(
        [sys.executable, "sol.py"], stdin=slave, stdout=slave, stderr=slave, env=env
    )
    trace = bytearray()

    def drain(seconds):
        limit = time.monotonic() + seconds
        while time.monotonic() < limit:
            if select.select([master], [], [], 0.05)[0]:
                trace.extend(os.read(master, 65536))
            if p.poll() is not None:
                return

    try:
        drain(4)
        assert b"Pronto" in trace and b"HARDWARE" in trace, trace[-500:]
        for size in [(24, 80), (15, 50), (40, 130)]:
            termios.tcsetwinsize(slave, size)
            import signal

            p.send_signal(signal.SIGWINCH)
            drain(0.4)
        os.write(master, b"Liste 500 animais\r")
        drain(0.3)
        os.write(master, b"\x1b")
        drain(4)
        assert b"Cancelado" in trace, trace[-500:]
        os.write(master, b"Ola\r")
        drain(5)
        db = sqlite3.connect(root / "sol.db")
        assert db.execute("SELECT count(*) FROM interrupted").fetchone()[0] == 1
        assert db.execute("SELECT q FROM chat").fetchall() == [("Ola",)]
        print("Resize, cancellation and next answer OK", flush=True)
        import json

        for i in range(3):
            os.write(master, b"/benchmark monitor\r")
            for _ in range(120):
                drain(0.5)
                rows = db.execute("SELECT result FROM benchmarks").fetchall()
                if len(rows) == 2 * (i + 1):
                    break
            assert len(rows) == 2 * (i + 1), trace[-500:]
            for row in rows[-2:]:
                report = json.loads(row[0])
                print(
                    report["monitor"], report["tps"], report["tps_sd"], report["actual"], flush=True
                )
            drain(0.5)
        os.write(master, b"/sair\r")
        drain(0.5)
        os.write(master, b"s")
        drain(4)
        assert p.wait(5) == 0
    finally:
        if p.poll() is None:
            p.kill()
        os.close(master)
        os.close(slave)
