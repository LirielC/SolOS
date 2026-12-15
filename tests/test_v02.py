import io
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import sol
from solos.engine import Cancelled, Config, consume
from solos.interface import panel
from solos.monitor import GPU, cpu_load, rates, usb_path
from solos.performance import benchmark, summary


def stream(*items):
    raw = b"".join(
        b"data: "
        + (json.dumps(x, ensure_ascii=False).encode() if isinstance(x, dict) else x)
        + b"\r\n\r\n"
        for x in items
    )
    return io.BufferedReader(io.BytesIO(raw), buffer_size=2)


class Streaming(unittest.TestCase):
    def test_unicode_and_usage(self):
        delta = {"choices": [{"delta": {"content": "ação\x1b"}}]}
        stats, emitted = {}, []
        r = stream(
            delta,
            delta,
            {
                "usage": {"completion_tokens": 7, "total_tokens": 11},
                "timings": {"predicted_per_second": 8.1},
            },
            b"[DONE]",
        )
        self.assertEqual(
            consume(r, emitted.append, stats, time.monotonic(), threading.Event()), "açãoação"
        )
        self.assertEqual(emitted, ["ação", "ação"])
        self.assertEqual(stats["output"], 7)
        self.assertEqual(stats["tokens"], 11)
        self.assertEqual(stats["tps"], 8.1)
        self.assertIn("ttft", stats)

    def test_missing_usage(self):
        stats = {}
        consume(stream(b"[DONE]"), print, stats, time.monotonic(), threading.Event())
        self.assertNotIn("tps", stats)

    def test_cancel_disconnect(self):
        cancel = threading.Event()
        with self.assertRaises(RuntimeError):
            consume(stream({}), print, {}, time.monotonic(), cancel)
        cancel.set()
        with self.assertRaises(Cancelled):
            consume(stream({}, b"[DONE]"), print, {}, time.monotonic(), cancel)

    def test_devices(self):
        self.assertEqual(cpu_load([0] * 5, [20, 10, 20, 40, 10]), 50)
        self.assertIsNone(cpu_load([0] * 5, [0] * 5))
        self.assertEqual(rates((0, 2048), (4096, 4096), 1), (2, 1))
        self.assertIsNone(usb_path("nvme0n1p2"))
        self.assertIsNone(usb_path("../sda2"))
        with patch("ctypes.CDLL", side_effect=OSError):
            self.assertEqual(GPU().sample(), {})
        self.assertIn("GPU indisponível", panel({}))

    def test_stats(self):
        self.assertEqual(summary([{"tps": 4}, {"tps": 10}, {"tps": 5}])["tps"], 5)
        self.assertNotIn("tps", summary([{}, {"tps": 1}]))
        with self.assertRaises(ValueError):
            Config(threads=0)


class Upgrade(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "docs").mkdir()
        (self.root / "models").mkdir()
        conn = sqlite3.connect(self.root / "sol.db")
        conn.executescript("""CREATE TABLE settings(k TEXT PRIMARY KEY,v TEXT);
            CREATE TABLE chat(model TEXT,q TEXT,a TEXT);
            INSERT INTO settings VALUES('layers','12');
            INSERT INTO chat VALUES('m','q','a');""")
        conn.close()
        self.app = sol.App(self.root)
        self.app.mem = sol.Memory(self.root)
        self.addCleanup(self.app.mem.db.close)
        self.app.current = self.root / "models/m"

    def test_migrate(self):
        app = self.app
        self.assertEqual(app.config(app.current).layers, 12)
        self.assertEqual(app.mem.history("m"), [("q", "a")])
        app.execute("/monitor")
        self.assertEqual(app.mem.get("monitor"), "1")
        app.execute("/tema mono")
        self.assertEqual(app.mem.get("theme"), "mono")

    def test_rollback(self):
        app = self.app
        old = app.current
        app.engine.process = object()
        app.engine.config = Config(12)

        def load_after_stop(model, config):
            if model != old:
                app.engine.process = None
                raise RuntimeError("GGUF")

        with (
            patch.object(app, "ready", return_value=True),
            patch.object(app.engine, "start", side_effect=load_after_stop) as load,
        ):
            with self.assertRaises(RuntimeError):
                app.load(self.root / "other", Config())
            self.assertEqual(load.call_args.args, (old, Config(12)))
            self.assertEqual(app.current, old)

    def test_missing_split_keeps_running_model(self):
        app = self.app
        old = app.current
        running = object()
        app.engine.process = running
        first = self.root / "new-00001-of-00002.gguf"
        first.write_bytes(b"GGUF")
        with patch.object(app, "ready", return_value=True):
            with self.assertRaisesRegex(ValueError, "new-00002-of-00002.gguf"):
                app.load(first, Config())
        self.assertIs(app.engine.process, running)
        self.assertEqual(app.current, old)

    def test_benchmark_restore(self):
        app = self.app

        def load(model, cfg):
            app.engine.config = cfg
            if cfg.layers == 999:
                raise RuntimeError("sem VRAM")

        with (
            patch.object(app.engine, "start", side_effect=load),
            patch.object(app.engine, "generate", return_value="test") as generate,
            patch("solos.monitor.Monitor.sample", return_value={}),
        ):
            benchmark(app, "comparar")
            self.assertEqual(generate.call_count, 12)
            self.assertEqual(app.engine.config, Config())
            self.assertEqual(app.mem.history("m"), [("q", "a")])
            self.assertEqual(app.mem.db.execute("SELECT count(*) FROM benchmarks").fetchone()[0], 3)
            self.assertFalse(app.monitor.enabled.is_set())


class BackendTests(unittest.TestCase):
    def test_cpu_only_log(self):
        info = {"backend": "CPU"}
        engine = sol.Engine()
        logs = ["offloaded 24/25 layers to GPU", "CPU_Mapped model buffer size = 300 MiB"]
        engine.logs(logs, info)
        self.assertEqual(info, {"backend": "CPU", "layers": "0/25"})
        engine.logs(logs + ["CUDA0 model buffer size = 363.35 MiB"], info)
        self.assertEqual(info, {"backend": "CUDA", "layers": "24/25"})
