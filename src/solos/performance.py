import json
import os
import statistics
from dataclasses import asdict, replace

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


def benchmark(app, mode):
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
