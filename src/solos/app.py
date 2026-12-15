import json
import os
import queue
import sqlite3
import threading
from dataclasses import asdict, replace
from functools import cached_property
from pathlib import Path

from .database import DOC_EXTS, Memory, clean, discover_models, files, format_size
from .engine import Cancelled, Config, Engine, find_draft_model
from .monitor import GPU, Monitor
from .performance import autotune, benchmark, describe

HELP = """F2 /modelos · /usar N · /camadas auto|0–999 · /threads 1–128 · /contexto 128–131072
F3 /monitor · /status · /cpu · /gpu · /memoria · /stats
F4 /performance · /benchmark [qwen3|contexto|carga|comparar|monitor] · /autotune [rapido|completo] · /resultados
F5 /docs · /indexar · /rag · /historico
F6 /config · /pensar · /draft auto|off|N · /kv f16|q8_0|q4_0 · /tema [ambar|mono]
/idioma auto|pt|en · /language auto|pt|en · /novo ou /new
Esc cancela · PgUp/PgDn rolam · F10 ou /sair desliga"""


def stats(e):
    s, i = e.stats, e.info
    return (
        f"{s.get('tps', 'N/D')} tok/s · TTFT {s.get('ttft', 'N/D')} ms · "
        f"CTX {s.get('tokens', '—')}/{i.get('ctx', '—')} · GPU {i.get('layers', 'N/D')} · "
        f"Prompt {s.get('prompt', 'N/D')} tok/s · Total {s.get('total', '—')} s"
    )


def details(data, group):
    keys = {
        "gpu": "name gpu vram_total vram_used vram_free temp watts clock mem_clock fan pstate",
        "cpu": "cpu mhz cpu_temp loadavg",
        "memoria": "ram MemTotal MemAvailable Cached SwapTotal ui engine",
        "usb": "physical size used free outside read write read_total write_total",
    }
    groups = keys if group == "status" else [group]
    lines = []
    for name in groups:
        lines.append(
            name.upper()
            + " · "
            + "  ".join(f"{k} {data.get(k, 'N/D')}" for k in keys[name].split())
        )
    if group in ("cpu", "status"):
        lines.append(
            "  ".join(
                f"{k} {v}%" for k, v in data.items() if k.startswith("cpu") and k[3:].isdigit()
            )
        )
    return "\n".join(lines)


class App:
    @cached_property
    def gpu_name(self):
        gpu = GPU()
        try:
            return gpu.sample().get("name")
        finally:
            gpu.close()

    def __init__(self, root, classic=False):
        self.root = root
        self.classic = classic
        self.engine = Engine()
        self.monitor = Monitor(root, self.engine)
        self.commands = queue.Queue(1)
        self.events = queue.Queue(256)
        self.current = None
        self.boot_model = None
        self.preference = None
        self.partial = []
        self.question = ""
        self.worker = threading.Thread(target=self.run, daemon=True)

    def send(self, kind, text):
        self.events.put((kind, clean(text)))

    def say(self, text):
        self.send("line", text)

    def watch(self, show):
        if show:
            self.monitor.enabled.set()
        else:
            self.monitor.enabled.clear()
        self.send("watch", "1" if show else "0")

    def submit(self, cmd):
        self.engine.cancelled.clear()
        self.commands.put_nowait(cmd)

    def ready(self):
        proc = self.engine.process
        return proc is not None and proc.poll() is None

    def run(self):
        self.mem = Memory(self.root)
        try:
            extra = os.getenv("SOL_MODELS")
            self.models = discover_models(self.root, Path(extra) if extra else None)
            self.monitor.thread.start()
            self.watch(not self.classic and self.mem.get("monitor", "1") == "1")
            self.send("theme", self.mem.get("theme", "ambar"))
            preferred = self.mem.get("model")
            upgrade = "qwen3-8b-q4_k_m.gguf"
            if not self.mem.get("qwen3_selected") and any(p.name == upgrade for p in self.models):
                preferred = upgrade
            index = next((i for i, p in enumerate(self.models, 1) if p.name == preferred), 1)
            cmd = f"/usar {index}" if self.models else "/modelos"
            initial = True
            while cmd != "/sair":
                self.partial, self.question = [], ""
                try:
                    self.execute(cmd)
                    if initial and self.ready() and os.getenv("SOL_PART"):
                        self.boot_model = (
                            self.current, self.engine.config, self.engine.info.copy()
                        )
                except Exception as exc:
                    if self.question:
                        try:
                            with self.mem.db:
                                self.mem.db.execute(
                                    "INSERT INTO interrupted VALUES (?,?,?)",
                                    (self.current.name, self.question, "".join(self.partial)),
                                )
                        except sqlite3.Error as error:
                            self.say("Erro ao salvar resposta parcial · " + str(error))
                        self.say("[Resposta incompleta · excluída do contexto]")
                    if self.engine.cancelled.is_set() or isinstance(exc, Cancelled):
                        self.say("Cancelado")
                        self.engine.cancelled.clear()
                        if self.current and not self.ready():
                            self.send("state", "Recuperando modelo")
                            try:
                                self.engine.start(self.current, self.config(self.current))
                            except Exception as err:
                                self.say(str(err))
                    else:
                        self.say("Erro · " + str(exc))
                initial = False
                self.send("ready", "")
                cmd = self.commands.get()
        finally:
            self.engine.stop()
            self.monitor.close()
            self.mem.db.close()

    def config(self, model):
        raw = self.mem.get("profile:" + model.name)
        if raw:
            return Config(**json.loads(raw))
        try:
            large = model.stat().st_size >= 2 * 1024**3
        except OSError:
            large = False
        if model.name == "qwen3-8b-q4_k_m.gguf" or large:
            return Config(layers=999, auto=True)
        return Config(int(self.mem.get("layers", "24")))

    def resolve_draft(self, model, cfg):
        models = getattr(self, "models", [])
        if cfg.draft == "off":
            return None
        if cfg.draft and cfg.draft != "auto":
            return next((p for p in models if p.name == cfg.draft), None)
        return find_draft_model(model, models)

    def load(self, model, cfg):
        old = self.current if self.ready() else None
        old_process = self.engine.process if old else None
        old_config = self.engine.config if old else None
        draft = self.resolve_draft(model, cfg)
        self.send("state", "Carregando " + model.name)
        try:
            if draft is not None:
                self.engine.start(model, cfg, draft=draft)
            else:
                self.engine.start(model, cfg)
            changes = {"model": model.name, "profile:" + model.name: json.dumps(asdict(cfg))}
            if model.name == "qwen3-8b-q4_k_m.gguf":
                changes["qwen3_selected"] = "1"
            if any(self.mem.get(k) != v for k, v in changes.items()):
                self.mem.update(changes)
        except Exception as error:
            if old and not self.engine.cancelled.is_set():
                if self.engine.process is not old_process or not self.ready():
                    self.send("state", "Recuperando " + old.name)
                    try:
                        previous_draft = self.resolve_draft(old, old_config)
                        options = {"draft": previous_draft} if previous_draft else {}
                        self.engine.start(old, old_config, **options)
                    except Exception as recovery:
                        raise RuntimeError(
                            f"{error} · Falha ao recuperar {old.name}: {recovery}"
                        ) from recovery
                self.say("Modelo anterior disponível · " + old.name)
            raise
        self.current = model
        extras = []
        if self.engine.info.get("auto"):
            layers_info = self.engine.info.get("layers", self.engine.info.get("requested_layers", ""))
            tag = "Auto VRAM · ajuste OOM" if self.engine.info.get("oom_fallback") else "Auto VRAM"
            extras.append(f"{tag} ({layers_info})" if layers_info != "" else tag)
        if self.engine.info.get("draft"):
            extras.append("Draft " + self.engine.info["draft"])
        if self.engine.info.get("kv_fallback"):
            extras.append("Cache KV incompatível · usando F16")
        if cfg.reasoning:
            extras.append("Reasoning ON")
        suffix = (" · " + " · ".join(extras)) if extras else ""
        self.say(f"Pronto {model.name} · {self.engine.info['load']} s{suffix}")

    def emit(self, delta):
        self.partial.append(delta)
        self.send("delta", delta)

    def execute(self, cmd):
        op, _, arg = cmd.partition(" ")
        arg = arg.strip()
        if op in ("/idioma", "/language", "/lang"):
            if arg and arg not in ("auto", "pt", "en"):
                raise ValueError("/idioma auto|pt|en")
            if arg:
                self.mem.set("language", arg)
            self.say("Idioma / Language · " + self.mem.get("language", "auto"))
        elif op in ("/novo", "/new") and self.current:
            self.mem.new_chat(self.current.name)
            self.say("Nova conversa · New chat")
        elif op == "/modelos":
            lines = []
            for n, p in enumerate(self.models, 1):
                try:
                    sz = f" ({format_size(p.stat().st_size)})"
                except OSError:
                    sz = ""
                lines.append(f"{n} {p.name}{sz}")
            self.say("Modelos GGUF\n" + "\n".join(lines))
        elif op == "/usar":
            if not 1 <= int(arg) <= len(self.models):
                raise ValueError("Modelo inexistente")
            model = self.models[int(arg) - 1]
            self.load(model, self.config(model))
        elif op in ("/pensar", "/think") and self.current:
            cur = self.config(self.current)
            nxt = not cur.reasoning if not arg else arg.lower() in ("on", "1", "sim", "true")
            self.load(self.current, replace(cur, reasoning=nxt))
        elif op == "/kv" and self.current:
            if arg not in ("f16", "q8_0", "q4_0"):
                raise ValueError("/kv f16|q8_0|q4_0")
            self.load(self.current, replace(self.config(self.current), kv_quant=arg))
        elif op == "/draft" and self.current:
            cur = self.config(self.current)
            if arg in ("", "auto", "off"):
                self.load(self.current, replace(cur, draft=arg or "auto"))
            else:
                idx = int(arg)
                if not 1 <= idx <= len(self.models):
                    raise ValueError("Modelo draft inexistente")
                self.load(self.current, replace(cur, draft=self.models[idx - 1].name))
        elif op in ("/camadas", "/threads", "/contexto") and self.current:
            if op == "/camadas" and arg.lower() == "auto":
                self.load(self.current, replace(self.config(self.current), layers=999, auto=True))
            else:
                key = {"/camadas": "layers", "/threads": "threads", "/contexto": "context"}[op]
                updates = {key: int(arg)}
                if op == "/camadas":
                    updates["auto"] = False
                self.load(self.current, replace(self.config(self.current), **updates))
        elif op == "/save-monitor":
            if self.preference is not None:
                self.mem.set("monitor", str(int(self.preference)))
                self.preference = None
        elif op == "/monitor":
            show = not self.monitor.enabled.is_set()
            self.mem.set("monitor", str(int(show)))
            self.watch(show)
            self.say("Monitor " + ("ativo" if show else "oculto"))
        elif op in ("/status", "/gpu", "/cpu", "/memoria"):
            active = self.monitor.enabled.is_set()
            previous = self.monitor.latest
            self.monitor.enabled.set()
            try:
                for _ in range(55):
                    if "cpu" in self.monitor.latest and (
                        active or self.monitor.latest is not previous
                    ):
                        break
                    self.engine.cancelled.wait(0.05)
                self.say(details(self.monitor.latest, op[1:]))
            finally:
                if not active:
                    self.monitor.enabled.clear()
        elif op == "/stats":
            self.say(stats(self.engine))
        elif op == "/benchmark":
            if not self.ready() or arg not in ("", "qwen3", "contexto", "carga", "comparar", "monitor"):
                raise ValueError("Carregue um modelo e use /benchmark [qwen3|contexto|carga|comparar|monitor]")
            benchmark(self, arg)
        elif op == "/autotune":
            if not self.ready() or arg not in ("", "rapido", "completo"):
                raise ValueError("Carregue um modelo e use /autotune [rapido|completo]")
            autotune(self, arg or "rapido")
        elif op in ("/performance", "/resultados"):
            self.say(
                stats(self.engine)
                + "\n/benchmark [qwen3|contexto|carga|comparar|monitor] · /autotune [rapido|completo]"
            )
            for ts, raw in self.mem.db.execute(
                "SELECT created,result FROM benchmarks ORDER BY rowid DESC LIMIT 8"
            ):
                self.say(ts + " " + describe(json.loads(raw)))
        elif op == "/indexar":
            self.send("state", "Indexando")
            embed = self.engine.embed if self.ready() else None
            skipped = self.mem.index(embed=embed)
            mode = (
                f" · {self.mem.last_vectors} vetores semânticos"
                if self.mem.last_vectors
                else " · lexical"
            )
            self.say(
                "Índice atualizado"
                + mode
                + (" · ignorados " + ", ".join(skipped) if skipped else "")
            )
        elif op == "/docs":
            vecs = self.mem.vector_count()
            self.say(
                "RAG "
                + self.mem.get("rag", "1")
                + f" ({vecs} vetores)"
                + " · /indexar · /rag\n"
                + "\n".join(p.name for p in files(self.mem.docs, DOC_EXTS))
            )
        elif op == "/rag":
            self.mem.set("rag", "0" if self.mem.get("rag", "1") == "1" else "1")
            self.say("RAG " + self.mem.get("rag"))
        elif op == "/historico" and self.current:
            for q, a in self.mem.history(self.current.name):
                self.say("Você · " + q + "\nSol · " + a)
        elif op == "/config":
            self.say(
                str(self.engine.config)
                + "\n/tema ambar|mono · /modo classic|tui · /threads N · /contexto N"
            )
        elif op == "/tema" and arg in ("ambar", "mono"):
            self.mem.set("theme", arg)
            self.send("theme", arg)
        elif op == "/modo" and arg in ("classic", "tui"):
            self.mem.set("mode", arg)
            self.say("Próximo boot · " + arg)
        elif op == "/ajuda":
            self.say(HELP)
        elif op.startswith("/"):
            self.say("Comando indisponível · /ajuda")
        elif cmd and self.ready():
            self.question = cmd
            self.send("state", "Processando pergunta")
            _, sources = self.mem.ask(
                self.current.name,
                cmd,
                lambda m: self.engine.generate(m, self.emit),
                embed=self.engine.embed,
                runtime={
                    "model": self.current.name,
                    "backend": self.engine.info.get("backend"),
                    "gpu_layers": self.engine.info.get("layers"),
                    "nvidia_device": self.gpu_name,
                },
            )
            self.send("finish", " · ".join(sources))
        elif cmd:
            self.say("Selecione um GGUF com /usar N")
