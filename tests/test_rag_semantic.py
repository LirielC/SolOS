import io
import json
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

import sol
from solos.database import (
    Memory,
    chunk_text,
    cosine,
    discover_models,
    extract_pdf_text,
    format_size,
)
from solos.engine import Engine


def fake_pdf(text):
    stream = zlib.compress(f"BT /F1 12 Tf ({text}) Tj ET".encode("latin-1"))
    return b"%PDF-1.4\n1 0 obj\n<< /Filter /FlateDecode >>\nstream\n" + stream + b"\nendstream\nendobj\n%%EOF"


class SemanticRagAndModelsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "docs").mkdir()
        (self.root / "models").mkdir()
        self.mem = Memory(self.root)
        self.addCleanup(self.mem.db.close)

    def test_chunk_text_smart_breaks(self):
        text = ("Paragrafo um com texto claro.\n\n" * 40).strip()
        chunks = chunk_text(text, size=200, overlap=40)
        self.assertGreater(len(chunks), 3)
        self.assertEqual(chunks[0][0], 0)
        self.assertTrue(all(len(c) <= 200 for _, c in chunks))

    def test_pdf_extraction_and_indexing(self):
        pdf_path = self.root / "docs" / "manual.pdf"
        pdf_path.write_bytes(fake_pdf("Protocolo SOL-9000 ativo"))
        self.assertIn("SOL-9000", extract_pdf_text(pdf_path.read_bytes()))
        self.mem.index()
        hits = self.mem.search("SOL-9000")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][0], "manual.pdf@0")

    def test_semantic_search_finds_synonym_without_lexical_overlap(self):
        (self.root / "docs" / "astro.md").write_text("Orbita eliptica de planetas", encoding="utf-8")
        (self.root / "docs" / "receita.md").write_text("Bolo de cenoura com chocolate", encoding="utf-8")

        def fake_embed(texts):
            out = []
            for t in texts:
                low = t.lower()
                if "orbita" in low or "astronomia" in low:
                    out.append([1.0, 0.0, 0.0])
                elif "bolo" in low or "sobremesa" in low:
                    out.append([0.0, 1.0, 0.0])
                else:
                    out.append([0.0, 0.0, 1.0])
            return out

        self.mem.index(embed=fake_embed)
        self.assertEqual(self.mem.last_vectors, 2)
        self.assertEqual(self.mem.vector_count(), 2)

        # Query has ZERO words in common with "Orbita eliptica de planetas"
        hits = self.mem.search("astronomia", embed=fake_embed)
        self.assertEqual(hits[0][0], "astro.md@0")

        # Cosine sanity check
        self.assertAlmostEqual(cosine([1.0, 0.0], [1.0, 0.0]), 1.0)
        self.assertAlmostEqual(cosine([1.0, 0.0], [0.0, 1.0]), 0.0)

    def test_discover_models_multipart_and_subdirs(self):
        extra = self.root / "sol_models"
        (extra / "qwen14b").mkdir(parents=True)
        (self.root / "models" / "small.gguf").write_bytes(b"GGUF")
        (extra / "qwen14b" / "qwen-14b-00001-of-00003.gguf").write_bytes(b"GGUF")
        (extra / "qwen14b" / "qwen-14b-00002-of-00003.gguf").write_bytes(b"GGUF")
        (extra / "qwen14b" / "qwen-14b-00003-of-00003.gguf").write_bytes(b"GGUF")
        (extra / ".hidden.gguf").write_bytes(b"GGUF")

        models = discover_models(self.root, extra)
        names = [m.name for m in models]
        self.assertEqual(names, ["small.gguf", "qwen-14b-00001-of-00003.gguf"])
        self.assertEqual(format_size(5 * 1024**3), "5.0 GiB")
        self.assertEqual(format_size(469 * 1024**2), "469 MiB")

    def test_large_model_defaults_to_auto_vram(self):
        app = sol.App(self.root)
        app.mem = self.mem
        big = self.root / "models" / "deepseek-14b.gguf"
        big.write_bytes(b"GGUF")

        class FakeStat:
            st_size = 8 * 1024**3

        with patch.object(Path, "stat", return_value=FakeStat()):
            cfg = app.config(big)
        self.assertTrue(cfg.auto)
        self.assertEqual(cfg.layers, 999)

    def test_engine_embed_http(self):
        engine = Engine()
        engine.key = "k"

        class FakeProc:
            def poll(self):
                return None

        engine.process = FakeProc()
        body = json.dumps({"data": [{"index": 0, "embedding": [0.5, 0.5]}]}).encode()
        with patch("solos.engine.HTTP.open", return_value=io.BytesIO(body)):
            vecs = engine.embed(["teste"])
        self.assertEqual(vecs, [[0.5, 0.5]])
