import tempfile
import unittest
from pathlib import Path

import sol
from solos.database import language_hint


class Conversation(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = sol.App(Path(folder.name))
        self.app.mem = sol.Memory(self.app.root)
        self.app.current = self.app.root / "sample.gguf"
        self.db = self.app.mem
        self.addCleanup(self.db.db.close)

    def prompt(self, q):
        messages = []
        self.db.ask("sample.gguf", q, lambda m: messages.extend(m) or "OK")
        return messages

    def test_switch(self):
        reply = self.prompt("quem e taylor swift")
        self.assertIn("português", reply[0]["content"])
        self.assertEqual(reply[-1]["content"], "quem e taylor swift")
        reply = self.prompt("Hello")
        self.assertEqual(len(reply), 4)
        self.assertIn("Reply in English", reply[0]["content"])
        self.assertEqual(reply[-1]["content"], "Hello")
        self.assertNotIn("document", reply[0]["content"].lower())

    def test_language_commands(self):
        self.app.execute("/language en")
        self.assertIn("Reply in English", self.prompt("Olá")[0]["content"])
        self.app.execute("/idioma pt")
        self.assertIn("português", self.prompt("Hello")[0]["content"])
        self.app.execute("/idioma auto")
        self.assertIn("Reply in English", self.prompt("Hey!")[0]["content"])

    def test_reset_keeps_history(self):
        self.prompt("Olá")
        self.app.execute("/new")
        self.assertEqual(len(self.prompt("Hello")), 2)
        self.assertEqual(len(self.db.history("sample.gguf")), 2)

    def test_no_fake_context(self):
        self.db.docs.mkdir()
        (self.db.docs / "a.txt").write_text("Hello, o projeto Lua foi aprovado.", encoding="utf8")
        self.db.index()
        self.assertEqual(self.prompt("Hello")[-1]["content"], "Hello")
        self.assertIn("a.txt@0", self.prompt("Projeto Lua")[-1]["content"])

    def test_accents(self):
        self.assertEqual(language_hint("Olá, você está bem?", "auto"), "pt")
        self.assertEqual(language_hint("How are you?", "auto"), "en")
        self.assertEqual(sol.clean("ação café avô à Ç É ã"), "ação café avô à Ç É ã")
