import tempfile
import unittest
from pathlib import Path
from sol import Memory, Engine, files


class TestSol(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "docs").mkdir()
        self.m = Memory(self.root)
        self.addCleanup(self.m.db.close)

    def test_retrieval(self):
        p = self.m.docs / "nota.md"
        p.write_text("gravitação lunar", encoding="utf8")
        self.m.index()
        self.assertEqual(self.m.search("gravitacao?")[0][0], "nota.md@0")
        messages = []
        def generate(prompt):
            messages.extend(prompt)
            return "Lua"
        self.assertEqual(self.m.ask("a", "lunar", generate), ("Lua", ["nota.md@0"]))
        self.assertIn("gravitação", messages[-1]["content"])
        self.m.set("rag", "0")
        self.assertFalse(self.m.ask("a", "lunar", generate)[1])
        p.unlink()
        self.m.index()
        self.assertFalse(self.m.search("lunar"))

    def test_persistence(self):
        self.m.set("model", "b")
        self.m.ask("b", "2+2", lambda _: "4")
        other = Memory(self.root)
        self.addCleanup(other.db.close)
        self.assertEqual(other.get("model"), "b")
        self.assertEqual(other.history("b"), [("2+2", "4")])
        self.assertFalse(other.history("a"))

    def test_invalid(self):
        p = self.root / "invalid.gguf"
        p.write_bytes(b"no")
        self.assertEqual(files(self.root, {".gguf"}), [p])
        with self.assertRaises(ValueError):
            Engine().start(p, "0")
