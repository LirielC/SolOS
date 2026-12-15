import json
import os
import statistics
import tempfile
from dataclasses import asdict, replace
from pathlib import Path

from .database import Memory, system_prompt
from .engine import Cancelled, estimate_layers, gguf_layers
from .monitor import hardware, vram_info

PROMPT = [
    {"role": "user", "content": "Enumere os números de 1 a 200, um por linha, sem comentários."}
]


def summary(rows):
    result = {}
    for key in ("tps", "prompt", "ttft", "total"):
        values = [s[key] for s in rows if key in s]
        if len(values) == len(rows):
            result[key] = round(statistics.median(values), 2)
            result[key + "_sd"] = round(statistics.pstdev(values), 2)
    return result


def describe(row):
    actual = row.get("actual", {})
    if row.get("experiment") == "carga":
        first = row["boot"]
        comparison = "" if row["same_backend"] else " · backend, camadas ou contexto mudaram"
        return (
            f"{row['model']} · 1ª carga {first['load']} s ({first.get('layers', 'N/D')}) · "
            f"recarga {actual['load']} s ({actual.get('layers', 'N/D')}){comparison}"
        )
    if row.get("experiment") == "contexto":
        return (
            f"CTX {actual.get('ctx', 'N/D')} (pedido {row['context']}) · "
            f"{actual.get('backend', 'N/D')} {actual.get('layers', 'N/D')} · "
            f"KV {actual.get('kv_fallback', row['kv_quant'])} · "
            f"VRAM {row.get('vram_used', 'N/D')} MiB · "
            f"TTFT {row.get('ttft', 'N/D')} ms · {row.get('tps', 'N/D')} tok/s"
        )
    if row.get("scenario"):
        return (
            f"{row['scenario']} · {row['model']} · {actual.get('backend', 'N/D')} "
            f"{actual.get('layers', 'N/D')} · recarga {actual.get('load', 'N/D')} s · "
            + (row.get("error") or (
                f"TTFT {row.get('ttft', 'N/D')} ms · {row.get('tps', 'N/D')} tok/s"
            ))
        )
    hw = row.get("hardware", {})
    return (
        f"{row['model']} · {actual.get('backend', 'N/D')} · {actual.get('layers', 'N/D')} camadas "
        f"(pedido {row['layers']}) · monitor "
        f"{'on' if row['monitor'] else 'off'} · "
        f"{row.get('error') or str(row.get('tps', 'N/D')) + ' tok/s'}"
        f" · desvio {row.get('tps_sd', 'N/D')} · TTFT {row.get('ttft', 'N/D')} ms"
        f" · prompt {row.get('prompt', 'N/D')} tok/s · VRAM {hw.get('vram_used', 'N/D')} MiB"
        f" · GPU {hw.get('temp', 'N/D')} °C"
    )


def benchmark_qwen3(app):
    engine, model = app.engine, app.current
    if not model.name.lower().startswith("qwen3-8b-"):
        raise ValueError("Selecione o Qwen3 8B em F2 para executar este benchmark")
    config = engine.config
    draft_name = engine.info.get("draft")
    draft = next((p for p in app.models if p.name == draft_name), None)
    options = {"draft": draft} if draft else {}
    app.send("state", "Benchmark Qwen3 · recarregando modelo")
    try:
        engine.start(model, config, **options)
    except (RuntimeError, OSError, ValueError):
        if not engine.cancelled.is_set() and not app.ready():
            try:
                engine.start(model, config, **options)
            except (RuntimeError, OSError, ValueError) as recovery:
                app.say(f"Falha ao recuperar o modelo · {recovery}")
        raise
    actual = engine.info.copy()
    question = "Explique em quatro passos como verificar um backup local."
    short = [
        {"role": "system", "content": system_prompt(question, "pt", [])},
        {"role": "user", "content": question},
    ]
    topics = (
        "O backup local protege o histórico, os documentos e as configurações. ",
        "O manifesto registra o tamanho dos arquivos e seus hashes SHA-256. ",
        "A restauração de teste copia os dados para uma pasta isolada. ",
    )
    history = [
        message
        for topic in topics
        for message in (
            {"role": "user", "content": "Descreva esta etapa do projeto: " + topic},
            {"role": "assistant", "content": (topic * 12)[:700]},
        )
    ]
    with tempfile.TemporaryDirectory(prefix="solos-bench-") as directory:
        memory = Memory(Path(directory))
        try:
            memory.docs.mkdir()
            (memory.docs / "backup.txt").write_text(
                "Protocolo SOL-BACKUP. Gere o SHA-256 antes da cópia. "
                "Compare o hash do destino e teste a restauração em pasta isolada.",
                encoding="utf-8",
            )
            memory.index()
            doc_question = "Quais passos o protocolo SOL-BACKUP recomenda para verificar a cópia?"

            def document():
                memory.new_chat(model.name)
                memory.ask(model.name, doc_question, lambda messages: engine.generate(messages, benchmark=True))

            for label, run in (
                ("Chat curto", lambda: engine.generate(short, benchmark=True)),
                ("Conversa longa", lambda: engine.generate(short[:1] + history + short[1:], benchmark=True)),
                ("Documentos (RAG lexical)", document),
            ):
                samples = []
                report = dict(
                    model=model.name, scenario=label, actual=actual,
                    monitor=app.monitor.enabled.is_set(), **asdict(config),
                )
                try:
                    for index in range(4):
                        if engine.cancelled.is_set():
                            raise Cancelled()
                        step = f"{index}/3" if index else "aquecimento"
                        app.send("state", f"Benchmark Qwen3 · {label} · {step}")
                        run()
                        if index:
                            samples.append(engine.stats.copy())
                    report.update(summary(samples), samples=samples)
                except (RuntimeError, OSError, ValueError) as error:
                    if engine.cancelled.is_set():
                        raise Cancelled() from error
                    report["error"] = str(error)
                with app.mem.db:
                    app.mem.db.execute(
                        "INSERT INTO benchmarks(result) VALUES (?)", (json.dumps(report),)
                    )
                app.say(describe(report))
        finally:
            memory.db.close()


def benchmark_profile(app, mode):
    engine, model = app.engine, app.current
    if not model.name.lower().startswith("qwen3-8b-"):
        raise ValueError("Selecione o Qwen3 8B em F2")
    original = engine.config
    original_info = engine.info.copy()
    draft = next((p for p in app.models if p.name == original_info.get("draft")), None)
    options = {"draft": draft} if draft else {}
    reports = []
    if mode == "carga":
        first = app.boot_model
        if not first or first[0] != model:
            raise ValueError("O Qwen3 8B precisa ser o modelo carregado automaticamente neste boot")
        _, boot_config, boot_info = first
        if boot_config != original or boot_info.get("draft") != original_info.get("draft"):
            raise ValueError("Restaure o perfil do boot ou reinicie com o perfil atual")
    try:
        if mode == "carga":
            app.send("state", "Benchmark · recarregando Qwen3 8B")
            engine.start(model, original, **options)
            actual = engine.info.copy()
            same = all(
                boot_info.get(key) == actual.get(key)
                for key in ("backend", "layers", "ctx", "kv_fallback")
            )
            reports.append(dict(
                experiment=mode, model=model.name, boot=boot_info, actual=actual,
                same_backend=same, profile=asdict(original),
            ))
        else:
            for context in (4096, 8192):
                config = replace(original, context=context, kv_quant="q8_0", flash_attn=True)
                app.send("state", f"Benchmark · carregando contexto {context}")
                engine.start(model, config, **options)
                actual = engine.info.copy()
                free, total = vram_info()
                samples = []
                for index in range(4):
                    if engine.cancelled.is_set():
                        raise Cancelled()
                    step = f"{index}/3" if index else "aquecimento"
                    app.send("state", f"Benchmark · contexto {context} · {step}")
                    engine.generate(PROMPT, benchmark=True)
                    if index:
                        samples.append(engine.stats.copy())
                reports.append(dict(
                    experiment=mode, model=model.name, actual=actual, samples=samples,
                    vram_used=total - free if total is not None and free is not None else "N/D",
                    **asdict(config), **summary(samples),
                ))
    finally:
        if engine.cancelled.is_set():
            engine.stop()
        elif engine.config != original or not app.ready():
            app.send("state", "Restaurando perfil do chat")
            engine.start(model, original, **options)
    with app.mem.db:
        app.mem.db.executemany(
            "INSERT INTO benchmarks(result) VALUES (?)",
            ((json.dumps(report),) for report in reports),
        )
    for report in reports:
        app.say(describe(report))


def benchmark(app, mode):
    if mode in ("contexto", "carga"):
        benchmark_profile(app, mode)
        return
    if mode == "qwen3":
        benchmark_qwen3(app)
        return
    engine = app.engine
    original = engine.config
    model = app.current
    enabled = app.monitor.enabled.is_set()
    plans = [(original, enabled)]
    if mode == "comparar":
        plans = [
            (replace(original, layers=n), enabled)
            for n in dict.fromkeys([0, original.layers if 0 < original.layers < 999 else 12, 999])
        ]
    elif mode == "monitor":
        plans = [(original, False), (original, True)]
    try:
        for config, show in plans:
            if engine.cancelled.is_set():
                raise Cancelled()
            app.watch(show)
            report = dict(model=model.name, cpu=hardware(), monitor=show, **asdict(config))
            try:
                if engine.config != config or not engine.process:
                    app.send("state", f"Carregando · {config.layers} camadas")
                    engine.start(model, config)
                rows = []
                for i in range(6):
                    if engine.cancelled.is_set():
                        raise Cancelled()
                    app.send("state", "Aquecendo" if not i else f"Benchmark {i}/5")
                    engine.generate(PROMPT, benchmark=True)
                    if i:
                        rows.append(engine.stats.copy())
                report.update(summary(rows), samples=rows, actual=engine.info.copy())
            except (RuntimeError, OSError, ValueError) as e:
                report["error"] = "Incompatível · " + str(e)
            if engine.cancelled.is_set():
                raise Cancelled()
            # One snapshot outside the timed region, even with monitoring disabled.
            from .monitor import Monitor

            sensor = Monitor(app.root, engine)
            try:
                report["hardware"] = sensor.sample()
            except OSError:
                report["hardware"] = {}
            finally:
                if sensor.gpu:
                    sensor.gpu.close()
            with app.mem.db:
                app.mem.db.execute(
                    "INSERT INTO benchmarks(result) VALUES (?)", (json.dumps(report),)
                )
            app.say(describe(report))
    finally:
        app.watch(enabled)
        if engine.config != original or not engine.process or engine.process.poll() is not None:
            engine.stop()
            engine.config = original
            if not engine.cancelled.is_set():
                engine.start(model, original)


def thread_candidates(cores, current):
    cores = max(1, cores or 4)
    raw = [current, max(1, cores // 2), max(1, round(cores * 0.75)), cores]
    return list(dict.fromkeys(min(128, max(1, t)) for t in raw))


def layer_candidates(model, config, free_mib, total_layers=None):
    raw = [config.layers]
    if free_mib and free_mib > 0:
        est = estimate_layers(model, config.context, free_mib, total_layers)
        raw.append(est)
        if est not in (0, 999):
            raw.append(max(0, est // 2))
        if est < 999:
            raw.append(999)
    else:
        raw.append(0)
    return list(dict.fromkeys(raw))


def pick_best(reports):
    valid = [r for r in reports if not r.get("error") and isinstance(r.get("tps"), (int, float))]
    if not valid:
        return None
    return max(valid, key=lambda r: (r["tps"], -r.get("ttft", 10**9)))


def _measure(app, model, config, repeats):
    engine = app.engine
    report = dict(
        model=model.name,
        cpu=hardware(),
        monitor=False,
        autotune=True,
        **asdict(config),
    )
    try:
        if engine.config != config or not engine.process:
            app.send("state", f"Autotune · {config.layers} cam / {config.threads} thr")
            engine.start(model, config)
        rows = []
        for i in range(repeats + 1):
            if engine.cancelled.is_set():
                raise Cancelled()
            app.send("state", "Autotune · aquecendo" if not i else f"Autotune · {i}/{repeats}")
            engine.generate(PROMPT, benchmark=True)
            if i:
                rows.append(engine.stats.copy())
        report.update(summary(rows), samples=rows, actual=engine.info.copy())
    except (RuntimeError, OSError, ValueError) as e:
        report["error"] = "Incompatível · " + str(e)
    if engine.cancelled.is_set():
        raise Cancelled()
    from .monitor import Monitor

    sensor = Monitor(app.root, engine)
    try:
        report["hardware"] = sensor.sample()
    except OSError:
        report["hardware"] = {}
    finally:
        if sensor.gpu:
            sensor.gpu.close()
    with app.mem.db:
        app.mem.db.execute("INSERT INTO benchmarks(result) VALUES (?)", (json.dumps(report),))
    app.say(describe(report))
    return report


def autotune(app, mode="rapido"):
    engine = app.engine
    original = engine.config
    model = app.current
    enabled = app.monitor.enabled.is_set()
    repeats = 4 if mode == "completo" else 2
    free_mib = vram_info()[0]
    total_layers = gguf_layers(model)
    reports = []
    applied = False
    try:
        app.watch(False)
        # Fase 1: otimizar camadas com threads atuais
        for n in layer_candidates(model, original, free_mib, total_layers):
            cfg = replace(original, layers=n, auto=False)
            reports.append(_measure(app, model, cfg, repeats))

        best_layer_row = pick_best(reports)
        best_layers = best_layer_row["layers"] if best_layer_row else original.layers

        # Fase 2: otimizar threads fixando a melhor camada encontrada
        tested_threads = {r["threads"] for r in reports if r["layers"] == best_layers}
        for t in thread_candidates(os.cpu_count(), original.threads):
            if t in tested_threads:
                continue
            cfg = replace(original, layers=best_layers, threads=t, auto=False)
            reports.append(_measure(app, model, cfg, repeats))

        winner = pick_best(reports)
        if not winner:
            raise RuntimeError("Nenhum perfil válido encontrado no autotune")

        best_cfg = replace(
            original,
            layers=winner["layers"],
            threads=winner["threads"],
            context=winner["context"],
            auto=False,
        )
        app.load(model, best_cfg)
        applied = True
        app.say(
            f"Autotune aplicado · {best_cfg.layers} camadas · {best_cfg.threads} threads · "
            f"{winner['tps']} tok/s · TTFT {winner.get('ttft', 'N/D')} ms"
        )
        return best_cfg
    finally:
        app.watch(enabled)
        if not applied and (
            engine.config != original or not engine.process or engine.process.poll() is not None
        ):
            engine.stop()
            engine.config = original
            if not engine.cancelled.is_set():
                engine.start(model, original)
