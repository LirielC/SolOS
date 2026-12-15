"""Exercise local GGUF inference and retrieval with a private temporary database."""
import os
from pathlib import Path
import tempfile
from sol import Engine, Memory

base = Path(os.getenv("SOL_BUILD", Path.home() / "solbuild"))
model = next((base / "chat/models").glob("*.gguf"))
os.environ["SOL_TOKENS"] = "64"
engine = Engine()
with tempfile.TemporaryDirectory() as tmp:
    memory = Memory(Path(tmp))
    try:
        memory.docs.mkdir()
        (memory.docs / "agenda.txt").write_text("O código da reunião de revisão é SOL-7429.", encoding="utf-8")
        memory.index()
        engine.start(model, os.getenv("LAYERS", "0"))
        answer, sources = memory.ask(model.name, "Qual é o código da reunião de revisão?", engine.generate)
        print(answer, sources)
        assert sources == ["agenda.txt@0"]
        assert answer and memory.history(model.name)[0][1] == answer
    finally:
        engine.stop()
        memory.db.close()
