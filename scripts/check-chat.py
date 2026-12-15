"""Exercise bilingual replies on a local GGUF without writing to the user's history."""

import sys
import tempfile
from pathlib import Path

from solos.database import Memory
from solos.engine import Engine

engine = Engine()
with tempfile.TemporaryDirectory() as folder:
    db = Memory(Path(folder))
    model = Path(sys.argv[1])
    try:
        engine.start(model, sys.argv[2])
        print(model.name, engine.info, flush=True)
        for question in (
            "quem e taylor swift",
            "Hello",
            "What is the capital of Brazil?",
            "Quanto é 15 vezes 12?",
            "Write a Python function to divide two numbers safely.",
        ):
            answer, hits = db.ask(model.name, question, engine.generate)
            assert not hits
            print(question, answer[:320], engine.stats.get("tps"), flush=True)
    finally:
        engine.stop()
        db.db.close()
