import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sol
from solos.engine import Cancelled, Config
from solos.performance import autotune, layer_candidates, pick_best, thread_candidates


class AutotuneTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "docs").mkdir()
        (self.root / "models").mkdir()
        self.model = self.root / "models" / "qwen3-8b-q4_k_m.gguf"
        self.model.write_bytes(b"GGUF" + b"\x00" * 64)
        self.app = sol.App(self.root)
        self.app.mem = sol.Memory(self.root)
        self.addCleanup(self.app.mem.db.close)
        self.app.current = self.model

    def test_thread_candidates(self):
        self.assertEqual(thread_candidates(12, 6), [6, 9, 12])
        self.assertEqual(thread_candidates(4, 2), [2, 3, 4])
        self.assertEqual(thread_candidates(1, 1), [1])

    def test_layer_candidates(self):
        # CPU-only
        self.assertEqual(layer_candidates(self.model, Config(layers=24), None), [24, 0])
        # GPU with ample VRAM (small test file fits 100% -> 999)
        self.assertEqual(layer_candidates(self.model, Config(layers=24), 7600, 37), [24, 999])

    def test_pick_best(self):
        rows = [
            {"layers": 0, "threads": 6, "tps": 8.0, "ttft": 500},
            {"layers": 24, "threads": 6, "tps": 45.0, "ttft": 180},
            {"layers": 24, "threads": 9, "tps": 45.0, "ttft": 120},
            {"layers": 999, "threads": 6, "error": "sem VRAM"},
        ]
        best = pick_best(rows)
        self.assertEqual((best["layers"], best["threads"]), (24, 9))
        self.assertIsNone(pick_best([{"error": "falhou"}]))

    def test_autotune_selects_and_persists_best_profile(self):
        app = self.app
        app.engine.config = Config(layers=24, threads=6, context=8192)
        scores = {
            (24, 6): (30.0, 200),
            (999, 6): (46.0, 150),
            (999, 9): (51.5, 110),
            (999, 12): (48.0, 130),
        }

        def fake_start(model, cfg):
            app.engine.config = cfg
            app.engine.info = {"backend": "CUDA", "layers": f"{cfg.layers}/37", "load": 1.0}

        def fake_generate(prompt, benchmark=False):
            tps, ttft = scores[(app.engine.config.layers, app.engine.config.threads)]
            app.engine.stats = {"tps": tps, "ttft": ttft, "prompt": 200.0, "total": 1.0}
            return "1\n2"

        with (
            patch("solos.performance.vram_info", return_value=(7600, 8188)),
            patch("solos.performance.os.cpu_count", return_value=12),
            patch("solos.monitor.Monitor.sample", return_value={"vram_used": 5100}),
            patch.object(app.engine, "start", side_effect=fake_start),
            patch.object(app.engine, "generate", side_effect=fake_generate),
            patch.object(app, "ready", return_value=True),
        ):
            best = autotune(app, "rapido")

        self.assertEqual((best.layers, best.threads), (999, 9))
        saved = json.loads(app.mem.get("profile:" + self.model.name))
        self.assertEqual(saved["layers"], 999)
        self.assertEqual(saved["threads"], 9)
        count = app.mem.db.execute("SELECT count(*) FROM benchmarks").fetchone()[0]
        self.assertEqual(count, 4)

    def test_autotune_command_validation_and_cancel_restores(self):
        app = self.app
        with self.assertRaises(ValueError):
            app.execute("/autotune invalido")

        original = Config(layers=12, threads=4, context=4096)
        app.engine.config = original

        def cancel_on_generate(prompt, benchmark=False):
            app.engine.cancelled.set()
            raise Cancelled()

        with (
            patch("solos.performance.vram_info", return_value=(None, None)),
            patch("solos.monitor.Monitor.sample", return_value={}),
            patch.object(app.engine, "start") as start_mock,
            patch.object(app.engine, "generate", side_effect=cancel_on_generate),
        ):
            with self.assertRaises(Cancelled):
                autotune(app, "rapido")
            self.assertEqual(app.engine.config, original)
            self.assertEqual(app.mem.get("profile:" + self.model.name), "")
            self.assertGreaterEqual(start_mock.call_count, 1)
