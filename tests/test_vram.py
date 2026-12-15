import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sol
from solos.engine import Config, Engine, estimate_layers, gguf_layers
from solos.monitor import vram_info


def make_gguf(path, block_count=36, pad_bytes=0):
    key = b"qwen3.block_count"
    data = bytearray(b"GGUF")
    data += struct.pack("<IQQ", 3, 0, 1)  # version=3, tensors=0, kv_count=1
    data += struct.pack("<Q", len(key)) + key
    data += struct.pack("<II", 4, block_count)  # type=uint32 (4), value=block_count
    if pad_bytes:
        data += b"\x00" * pad_bytes
    path.write_bytes(data)


class VramManagementTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "docs").mkdir()
        (self.root / "models").mkdir()

    def test_gguf_layers_parser(self):
        model = self.root / "models" / "qwen3-8b-q4_k_m.gguf"
        make_gguf(model, block_count=36)
        self.assertEqual(gguf_layers(model), 37)

        minimal = self.root / "models" / "minimal.gguf"
        minimal.write_bytes(b"GGUF" + b"\x00" * 16)
        self.assertIsNone(gguf_layers(minimal))

    def test_estimate_layers_full_partial_and_cpu(self):
        model = self.root / "models" / "model.gguf"
        make_gguf(model, block_count=36)

        class FakeStat:
            def __init__(self, mib):
                self.st_size = int(mib * 1024 * 1024)

        # Qwen3 8B (~4983 MiB) on RTX 4060 (~7600 MiB free) -> fits 100%
        with patch.object(Path, "stat", return_value=FakeStat(4983)):
            self.assertEqual(estimate_layers(model, 8192, 7600, total_layers=37), 999)

        # Larger 14B (~8800 MiB) on 8 GB GPU -> partial offload
        with patch.object(Path, "stat", return_value=FakeStat(8800)):
            layers = estimate_layers(model, 8192, 7600, total_layers=48)
            self.assertGreater(layers, 20)
            self.assertLess(layers, 48)

        # No GPU or tiny VRAM -> CPU fallback (0)
        with patch.object(Path, "stat", return_value=FakeStat(4983)):
            self.assertEqual(estimate_layers(model, 8192, None, total_layers=37), 0)
            self.assertEqual(estimate_layers(model, 8192, 500, total_layers=37), 0)

    def test_oom_log_detection(self):
        engine = Engine()
        info = {"backend": "CUDA"}
        engine.logs(["ggml_cuda_op: CUDA error: out of memory"], info)
        self.assertTrue(info.get("oom"))

    def test_auto_vram_oom_fallback(self):
        model = self.root / "models" / "qwen3-8b-q4_k_m.gguf"
        make_gguf(model, block_count=36)
        engine = Engine()
        attempts = []

        def fake_launch(m, cfg, layers):
            attempts.append(layers)
            engine.info = {"backend": "CUDA", "layers": f"{layers}/37", "load": 1.2}
            if layers > 25:
                engine.info["oom"] = True
                raise RuntimeError("Falha ao carregar")

        with patch.object(engine, "_launch", side_effect=fake_launch):
            engine.start(model, Config(layers=999, auto=True), vram_mib=7600)

        self.assertEqual(attempts, [999, 33, 24])
        self.assertTrue(engine.info["auto"])
        self.assertTrue(engine.info["oom_fallback"])
        self.assertEqual(engine.info["requested_layers"], 24)

    def test_vram_info_without_gpu(self):
        with patch("ctypes.CDLL", side_effect=OSError):
            self.assertEqual(vram_info(), (None, None))

    def test_auto_vram_is_measured_after_old_model_stops(self):
        model = self.root / "models" / "qwen3-8b-q4_k_m.gguf"
        make_gguf(model)
        engine = Engine()
        engine.process = object()

        def stop():
            engine.process = None

        def sample():
            self.assertIsNone(engine.process)
            return 7600, 8188

        with (
            patch.object(engine, "stop", side_effect=stop),
            patch("solos.engine.vram_info", side_effect=sample),
            patch.object(engine, "_launch") as launch,
        ):
            engine.start(model, Config(layers=999, auto=True))
        self.assertEqual(launch.call_args.args[2], 999)

    def test_app_camadas_auto_command(self):
        app = sol.App(self.root)
        app.mem = sol.Memory(self.root)
        self.addCleanup(app.mem.db.close)
        model = self.root / "models" / "qwen3-8b-q4_k_m.gguf"
        make_gguf(model, block_count=36)
        app.current = model

        def fake_start(m, cfg):
            app.engine.config = cfg
            app.engine.info = {
                "backend": "CUDA",
                "layers": "37/37",
                "load": 2.5,
                "auto": cfg.auto,
            }

        with patch.object(app.engine, "start", side_effect=fake_start):
            app.execute("/camadas auto")
            self.assertTrue(app.config(model).auto)
            app.execute("/camadas 16")
            self.assertFalse(app.config(model).auto)
            self.assertEqual(app.config(model).layers, 16)
