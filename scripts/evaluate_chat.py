#!/usr/bin/env python3
"""Run a small, repeatable bilingual quality check against a local GGUF."""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from solos.database import Memory, language_hint  # noqa: E402
from solos.engine import Config, Engine  # noqa: E402


CASES = (
    ("pt_greeting", "Olá!", "pt"),
    ("en_greeting", "Hello!", "en"),
    ("pt_identity", "Quem é Taylor Swift? Responda em uma frase.", "pt"),
    (
        "pt_accents",
        "Explique em uma frase a diferença entre memória e armazenamento, com acentuação correta.",
        "pt",
    ),
    ("en_factual", "What is the capital of Brazil? Answer in one sentence.", "en"),
    ("pt_math", "Quanto é 15 vezes 12? Responda diretamente.", "pt"),
    (
        "pt_code",
        "Escreva uma função Python dividir(a, b) que trate divisão por zero e inclua comentários em português.",
        "pt",
    ),
    (
        "en_code",
        "Write a short Python safe_divide function that handles division by zero.",
        "en",
    ),
)


def validate_backend(info, require_cuda):
    backend = info.get("backend", "unknown")
    if require_cuda and backend != "CUDA":
        raise RuntimeError(f"CUDA was required but the model started on {backend}")


def evaluate(model: Path, layers: str, require_cuda: bool = False):
    # Keep the run bounded and isolated from the user's persistent chat history.
    os.environ.setdefault("SOL_TOKENS", "512")
    engine = Engine()
    with tempfile.TemporaryDirectory(prefix="solos-eval-") as folder:
        memory = Memory(Path(folder))
        try:
            config = (
                Config(layers=999, auto=True)
                if layers == "auto"
                else Config(layers=int(layers))
            )
            engine.start(model, config)
            validate_backend(engine.info, require_cuda)
            for case_id, question, expected_language in CASES:
                memory.new_chat(model.name)
                answer, sources = memory.ask(
                    model.name,
                    question,
                    lambda messages: engine.generate(messages, evaluation=True),
                )
                yield {
                    "case": case_id,
                    "model": model.name,
                    "backend": engine.info.get("backend", "N/D"),
                    "layers": engine.info.get("layers", "N/D"),
                    "context": engine.info.get("ctx", "N/D"),
                    "expected_language": expected_language,
                    "detected_language": language_hint(question, "auto"),
                    "language_match": language_hint(question, "auto") == expected_language,
                    "question": question,
                    "answer": answer,
                    "sources": sources,
                    "tps": engine.stats.get("tps"),
                    # Review semantic correctness and code behavior manually; language match
                    # is only a routing check, not a measure of answer quality.
                    "review": {"accuracy": None, "conciseness": None, "code_valid": None},
                }
        finally:
            engine.stop()
            memory.db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path, help="caminho para o modelo GGUF")
    parser.add_argument("--layers", default="auto", help="camadas GPU (default: auto)")
    parser.add_argument(
        "--require-cuda",
        action="store_true",
        help="falha se o modelo não iniciar com camadas CUDA confirmadas",
    )
    parser.add_argument("--output", type=Path, help="arquivo JSONL de resultados; default: stdout")
    args = parser.parse_args()

    if not args.model.is_file():
        parser.error(f"modelo GGUF não encontrado: {args.model}")

    stream = args.output.open("w", encoding="utf-8") if args.output else sys.stdout
    try:
        for result in evaluate(args.model, args.layers, args.require_cuda):
            stream.write(json.dumps(result, ensure_ascii=False) + "\n")
            stream.flush()
    finally:
        if args.output:
            stream.close()


if __name__ == "__main__":
    main()
