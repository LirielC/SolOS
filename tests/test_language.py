import tempfile
import unittest
from pathlib import Path

import sol
from solos.database import language_hint, system_prompt
from scripts.evaluate_chat import CASES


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

    def test_runtime_context_reaches_chat_prompt(self):
        self.app.engine.info = {"backend": "CUDA", "layers": "37/37"}
        self.app.gpu_name = "NVIDIA GeForce RTX 4060"
        self.app.ready = lambda: True
        messages = []
        self.app.engine.generate = lambda prompt, emit: messages.extend(prompt) or "OK"
        self.app.execute("Você aprende enquanto conversamos?")
        prompt = messages[0]["content"]
        for fact in ("SolOS", "offline", "RTX 4060", "CUDA", "37/37", "does not update"):
            self.assertIn(fact, prompt)

    def test_identity_prompt_avoids_unrequested_specifics(self):
        prompt = system_prompt("Quem é Taylor Swift?", "auto", [])
        self.assertIn("one short sentence", prompt)
        self.assertIn("awards, records, statistics, and examples unless asked", prompt)

    def test_quality_check_covers_both_languages_and_requested_tasks(self):
        cases = {case_id: (question, lang) for case_id, question, lang in CASES}
        self.assertEqual(
            {lang for _, _, lang in CASES}, {"pt", "en"}
        )
        self.assertTrue({"pt_greeting", "en_greeting", "pt_math", "en_code"}.issubset(cases))
