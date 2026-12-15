import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sol
from solos.engine import Config, Engine, estimate_layers, find_draft_model, gguf_meta


def write_gguf(path, arch="qwen3", block_count=36):
    def kv_str(k, v):
        kb, vb = k.encode(), v.encode()
        return struct.pack("<Q", len(kb)) + kb + struct.pack("<IQ", 8, len(vb)) + vb

    def kv_u32(k, v):
        kb = k.encode()
        return struct.pack("<Q", len(kb)) + kb + struct.pack("<II", 4, v)

    data = bytearray(b"GGUF")
    data += struct.pack("<IQQ", 3, 0, 2)
    data += kv_str("general.architecture", arch)
    data += kv_u32(f"{arch}.block_count", block_count)
    path.write_bytes(data)


class Phase21SpeedupsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "docs").mkdir()
        (self.root / "models").mkdir()

    def test_gguf_meta_and_auto_draft_pairing(self):
        target = self.root / "models" / "qwen3-8b-q4_k_m.gguf"
        draft = self.root / "models" / "qwen3-0.6b-q4_k_m.gguf"
        other = self.root / "models" / "qwen2-0.5b-q4_k_m.gguf"
        write_gguf(target, arch="qwen3", block_count=36)
        write_gguf(draft, arch="qwen3", block_count=28)
        write_gguf(other, arch="qwen2", block_count=24)

        self.assertEqual(gguf_meta(target), {"arch": "qwen3", "layers": 37})
        sizes = {
            target.name: 5 * 1024**3,
            draft.name: 450 * 1024**2,
            other.name: 400 * 1024**2,
        }

        class FakeStat:
            def __init__(self, n):
                self.st_size = n

        orig_stat = Path.stat

        def fake_stat(p, *a, **kw):
            if p.name in sizes:
                return FakeStat(sizes[p.name])
            return orig_stat(p, *a, **kw)

        with patch.object(Path, "stat", fake_stat):
            picked = find_draft_model(target, [target, other, draft])
        self.assertEqual(picked, draft)

    def test_kv_quant_frees_vram_for_more_layers(self):
        model = self.root / "models" / "big.gguf"
        write_gguf(model, arch="qwen3", block_count=47)

        class FakeStat:
            st_size = 6500 * 1024**2

        with patch.object(Path, "stat", return_value=FakeStat()):
            l_f16 = estimate_layers(model, 16384, 7600, total_layers=48, kv_quant="f16")
            l_q8 = estimate_layers(model, 16384, 7600, total_layers=48, kv_quant="q8_0")
            l_q4 = estimate_layers(model, 16384, 7600, total_layers=48, kv_quant="q4_0")
        self.assertGreater(l_q8, l_f16)
        self.assertGreaterEqual(l_q4, l_q8)

    def test_instant_cancel_closes_response_without_killing_server(self):
        engine = Engine()
        closed = []
        killed = []

        class FakeResp:
            def close(self):
                closed.append(True)

        class FakeProc:
            def poll(self):
                return None

            def terminate(self):
                killed.append(True)

        engine.process = FakeProc()
        engine._response = FakeResp()
        engine.idle.clear()
        engine.cancel()
        self.assertEqual(closed, [True])
        self.assertEqual(killed, [])

    def test_vulkan_log_detection(self):
        engine = Engine()
        info = {"backend": "CPU"}
        engine.logs(
            ["offloaded 37/37 layers to GPU", "Vulkan0 model buffer size = 4980.00 MiB"],
            info,
        )
        self.assertEqual(info["backend"], "Vulkan")
        self.assertEqual(info["layers"], "37/37")

    def test_app_pensar_kv_and_draft_commands(self):
        app = sol.App(self.root)
        app.mem = sol.Memory(self.root)
        self.addCleanup(app.mem.db.close)
        model = self.root / "models" / "qwen3-8b-q4_k_m.gguf"
        write_gguf(model, arch="qwen3", block_count=36)
        app.models = [model]
        app.current = model

        def fake_start(m, cfg, draft=None):
            app.engine.config = cfg
            app.engine.info = {"backend": "CUDA", "layers": "37/37", "load": 1.0}

        with patch.object(app.engine, "start", side_effect=fake_start):
            app.execute("/pensar")
            self.assertTrue(app.config(model).reasoning)
            app.execute("/kv q4_0")
            self.assertEqual(app.config(model).kv_quant, "q4_0")
            app.execute("/draft off")
            self.assertEqual(app.config(model).draft, "off")
            with self.assertRaises(ValueError):
                app.execute("/kv invalid")
