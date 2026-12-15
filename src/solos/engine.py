import json
import os
import re
import secrets
import struct
import subprocess
import threading
import time
from dataclasses import dataclass, replace
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .database import clean
from .monitor import vram_info


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


HTTP = build_opener(ProxyHandler({}), LocalOnly())
URL = "http://127.0.0.1:8080"


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Config:
    layers: int = 24
    threads: int = 6
    context: int = 8192
    auto: bool = False
    flash_attn: bool = True
    kv_quant: str = "q8_0"
    reasoning: bool = False
    draft: str = ""

    def __post_init__(self):
        if not (
            0 <= self.layers <= 999
            and 1 <= self.threads <= 128
            and 128 <= self.context <= 131072
            and self.kv_quant in ("f16", "q8_0", "q4_0")
        ):
            raise ValueError("Camadas 0–999, threads 1–128, contexto 128–131072, kv f16|q8_0|q4_0")


_GGUF_SCALARS = {
    0: 1,  # uint8
    1: 1,  # int8
    2: 2,  # uint16
    3: 2,  # int16
    4: 4,  # uint32
    5: 4,  # int32
    6: 4,  # float32
    7: 1,  # bool
    10: 8,  # uint64
    11: 8,  # int64
    12: 8,  # float64
}


def _read_gguf_val(f, vtype):
    if vtype in _GGUF_SCALARS:
        size = _GGUF_SCALARS[vtype]
        raw = f.read(size)
        if len(raw) != size:
            raise EOFError()
        if vtype == 4:
            return struct.unpack("<I", raw)[0]
        if vtype == 5:
            return struct.unpack("<i", raw)[0]
        if vtype == 10:
            return struct.unpack("<Q", raw)[0]
        return None
    if vtype == 8:  # string
        raw_len = f.read(8)
        if len(raw_len) != 8:
            raise EOFError()
        slen = struct.unpack("<Q", raw_len)[0]
        if slen > 16 * 1024 * 1024:
            raise ValueError("GGUF string too large")
        if slen <= 256:
            return f.read(slen).decode("utf-8", errors="ignore")
        f.seek(slen, os.SEEK_CUR)
        return None
    if vtype == 9:  # array
        hdr = f.read(12)
        if len(hdr) != 12:
            raise EOFError()
        elem_type, count = struct.unpack("<IQ", hdr)
        if elem_type in _GGUF_SCALARS:
            f.seek(_GGUF_SCALARS[elem_type] * count, os.SEEK_CUR)
        else:
            for _ in range(count):
                _read_gguf_val(f, elem_type)
        return None
    raise ValueError(f"Unknown GGUF value type {vtype}")


def gguf_meta(model):
    meta = {}
    try:
        with model.open("rb") as f:
            hdr = f.read(24)
            if len(hdr) != 24 or hdr[:4] != b"GGUF":
                return meta
            version, _, kv_count = struct.unpack("<IQQ", hdr[4:])
            if version not in (2, 3) or kv_count > 65536:
                return meta
            for _ in range(kv_count):
                raw_klen = f.read(8)
                if len(raw_klen) != 8:
                    return meta
                klen = struct.unpack("<Q", raw_klen)[0]
                if klen > 4096:
                    return meta
                key = f.read(klen).decode("utf-8", errors="ignore")
                raw_t = f.read(4)
                if len(raw_t) != 4:
                    return meta
                vtype = struct.unpack("<I", raw_t)[0]
                val = _read_gguf_val(f, vtype)
                if key == "general.architecture" and isinstance(val, str) and val:
                    meta["arch"] = val
                elif key.endswith(".block_count") and isinstance(val, int) and val > 0:
                    meta["layers"] = val + 1
                if "arch" in meta and "layers" in meta:
                    break
    except (OSError, EOFError, ValueError, struct.error):
        return meta
    return meta


def gguf_layers(model):
    return gguf_meta(model).get("layers")


def find_draft_model(target, models):
    try:
        target_size = target.stat().st_size
    except OSError:
        return None
    if target_size < 2 * 1024**3:
        return None
    target_arch = gguf_meta(target).get("arch")
    if not target_arch:
        return None
    candidates = []
    for candidate in models:
        if candidate == target:
            continue
        try:
            size = candidate.stat().st_size
        except OSError:
            continue
        if size <= 0 or size > min(target_size * 0.25, 1.5 * 1024**3):
            continue
        if gguf_meta(candidate).get("arch") == target_arch:
            candidates.append((size, candidate))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def estimate_layers(model, context, free_mib, total_layers=None, kv_quant="q8_0"):
    if free_mib is None or free_mib <= 0:
        return 0
    try:
        model_mib = model.stat().st_size / (1024**2)
    except OSError:
        return 0
    if model_mib <= 0:
        return 0
    reserve = max(640, round(free_mib * 0.10))
    kv_scale = {"f16": 0.08, "q8_0": 0.045, "q4_0": 0.025}.get(kv_quant, 0.045)
    kv_mib = max(64, round(context * kv_scale))
    usable = free_mib - reserve - kv_mib
    if usable <= 0:
        return 0
    if model_mib <= usable:
        return 999
    if total_layers and total_layers > 0:
        ratio = usable / model_mib
        return max(0, min(total_layers, int(total_layers * ratio)))
    return max(0, int((usable / model_mib) * 32))


def _step_down_layers(current, total_layers=None):
    if current <= 0:
        return None
    if current >= 999:
        if total_layers and total_layers > 4:
            return total_layers - 4
        return 32
    nxt = int(current * 0.75)
    if nxt == current:
        nxt = current - 1
    return max(0, nxt)


def events(response):
    # Iteration over HTTPResponse reassembles split TCP reads before UTF-8 decoding.
    data = []
    for raw in response:
        line = raw.decode("utf-8").rstrip("\r\n")
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
        elif not line and data:
            payload = "\n".join(data)
            data.clear()
            if payload == "[DONE]":
                return
            item = json.loads(payload)
            if "error" in item:
                raise RuntimeError(str(item["error"]))
            yield item
    raise RuntimeError("Fluxo interrompido antes de [DONE]")


def consume(response, emit, metrics, start, cancelled):
    parts = []
    for event in events(response):
        if cancelled.is_set():
            raise Cancelled()
        usage = event.get("usage") or {}
        timings = event.get("timings") or {}
        for key, value in (
            ("tokens", usage.get("total_tokens")),
            ("output", usage.get("completion_tokens")),
            ("tps", timings.get("predicted_per_second")),
            ("prompt", timings.get("prompt_per_second")),
        ):
            if isinstance(value, (int, float)):
                metrics[key] = round(value, 2)
        for choice in event.get("choices", []):
            delta = clean(choice.get("delta", {}).get("content") or "")
            if delta:
                if not parts:
                    metrics["ttft"] = round((time.monotonic() - start) * 1000)
                parts.append(delta)
                emit(delta)
    if cancelled.is_set():
        raise Cancelled()
    metrics["total"] = round(time.monotonic() - start, 3)
    return "".join(parts)


class Engine:
    def __init__(self):
        self.process = None
        self.cancelled = threading.Event()
        self.idle = threading.Event()
        self.idle.set()
        self.stats = {}
        self.info = {}
        self.config = Config()
        self.model = None
        self._response = None

    def cancel(self):
        self.cancelled.set()
        resp = self._response
        if resp is not None:
            # Instant slot cancellation without restarting llama-server or reloading from USB.
            try:
                resp.close()
            except OSError:
                pass
            return
        proc = self.process
        if proc and not self.idle.is_set() and proc.poll() is None:
            proc.terminate()

    def stop(self):
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.reader.join(2)
            self.process.stdout.close()
            self.process = None

    def logs(self, pipe, info):
        actual = 0
        total = None
        cuda = False
        for line in pipe:
            match = re.search(r"offloaded (\d+)/(\d+) layers to GPU", line)
            if match:
                actual, total = int(match[1]), match[2]
            # b13269 can claim offload even on CPU-only builds.
            allocation = re.search(
                r"(CUDA|Vulkan)[0-9]+ model buffer size\s*=\s*([0-9.]+)", line
            )
            if allocation and float(allocation[2]) > 0:
                cuda = True
                info["backend"] = allocation[1]
            if total and (allocation or match):
                info["layers"] = f"{actual if cuda else 0}/{total}"
            context = re.search(r"n_ctx_slot = (\d+)", line)
            if context:
                info["ctx"] = int(context[1])
            if "no usable GPU" in line or "no CUDA-capable device" in line:
                info["backend"] = "CPU"
            low = line.lower()
            if re.search(r"\b(?:error|failed|invalid|missing)\b", low) or re.search(r"\sE\s", line):
                info["load_error"] = clean(line.strip())[-250:]
            if "cache type" in low and "does not divide n_embd_head_" in low:
                info["kv_incompatible"] = True
            if (
                "out of memory" in low
                or "cudamalloc failed" in low
                or "failed to allocate cuda" in low
            ):
                info["oom"] = True

    def request(self, path, body=None):
        return Request(
            URL + path,
            body,
            {"Content-Type": "application/json", "Authorization": "Bearer " + self.key},
        )

    def _launch(self, model, config, layers, draft=None):
        self.stop()
        self.model, self.config = model, config
        self.stats = {}
        self.info = {"backend": "CPU"}
        self.key = secrets.token_hex(32)
        args = [
            "llama-server",
            "--offline",
            "--no-ui",
            "--embedding",
            "--reasoning",
            "on" if config.reasoning else "off",
            "--api-key",
            self.key,
            "-m",
            str(model),
            "-ngl",
            str(layers),
            "-c",
            str(config.context),
            "-t",
            str(config.threads),
            "--batch-size",
            "1024",
            "--ubatch-size",
            "512",
            "--cache-reuse",
            "256",
            "--parallel",
            "1",
            "--verbosity",
            "4",
            "--host",
            "127.0.0.1",
            "--port",
            "8080",
        ]
        if config.flash_attn:
            args.extend(["--flash-attn", "on"])
        if config.kv_quant in ("q8_0", "q4_0"):
            args.extend(["--cache-type-k", config.kv_quant, "--cache-type-v", config.kv_quant])
        if draft is not None:
            args.extend(["-md", str(draft), "--draft-max", "8", "--draft-min", "2", "--draft-p-min", "0.7"])
            self.info["draft"] = draft.name
        now = time.monotonic()
        self.process = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )
        self.reader = threading.Thread(
            target=self.logs, args=(self.process.stdout, self.info), daemon=True
        )
        self.reader.start()
        try:
            while time.monotonic() - now < 600:
                if self.cancelled.is_set():
                    raise Cancelled()
                if self.process.poll() is not None:
                    code = self.process.returncode
                    self.stop()
                    if self.info.get("oom"):
                        reason = "memória insuficiente para o perfil solicitado"
                    elif self.info.get("kv_incompatible"):
                        reason = "cache KV incompatível com o GGUF"
                    else:
                        reason = self.info.get("load_error", f"llama-server encerrou com código {code}")
                    raise RuntimeError(f"Falha ao carregar {model.name}: {reason}")
                try:
                    with HTTP.open(self.request("/v1/models"), timeout=2) as r:
                        if json.load(r).get("data") and self.process.poll() is None:
                            with HTTP.open(self.request("/health"), timeout=2) as h:
                                if json.load(h).get("status") == "ok":
                                    self.info["load"] = round(time.monotonic() - now, 2)
                                    return
                except OSError:
                    pass
                self.cancelled.wait(0.2)
            raise RuntimeError("Tempo de carga excedido")
        except BaseException:
            self.stop()
            raise

    def start(self, model, layers, vram_mib=None, draft=None):
        config = layers if isinstance(layers, Config) else Config(int(layers))
        split = re.fullmatch(r"(.+)-(\d{5})-of-(\d{5})\.gguf", model.name, re.IGNORECASE)
        if split:
            prefix, part, total = split.groups()
            if int(part) != 1 or not 1 <= int(total) <= 999:
                raise ValueError("Selecione a primeira parte de um GGUF dividido válido")
            for index in range(1, int(total) + 1):
                name = f"{prefix}-{index:05d}-of-{total}{model.suffix}"
                if not model.with_name(name).is_file():
                    raise ValueError(f"Parte ausente do GGUF: {name}")
        if not model.is_file():
            raise ValueError(f"Arquivo GGUF ausente: {model.name}")
        with model.open("rb") as f:
            if f.read(4) != b"GGUF":
                raise ValueError("Cabeçalho GGUF inválido")
        if not config.auto:
            self._launch_compatible(model, config, config.layers, draft)
            return
        total_layers = gguf_layers(model)
        if vram_mib is None:
            # Measure the VRAM available to the new process after releasing the old model.
            self.stop()
            free_mib = vram_info()[0]
        else:
            free_mib = vram_mib
        target = estimate_layers(
            model, config.context, free_mib, total_layers, kv_quant=config.kv_quant
        )
        fallback = False
        while True:
            try:
                self._launch_compatible(model, config, target, draft)
                self.info["auto"] = True
                self.info["requested_layers"] = target
                if fallback:
                    self.info["oom_fallback"] = True
                return
            except RuntimeError:
                if self.cancelled.is_set() or not self.info.get("oom"):
                    raise
                nxt = _step_down_layers(target, total_layers)
                if nxt is None:
                    raise
                fallback = True
                target = nxt

    def _launch_compatible(self, model, config, layers, draft):
        options = {"draft": draft} if draft is not None else {}
        try:
            self._launch(model, config, layers, **options)
        except RuntimeError:
            if self.cancelled.is_set() or config.kv_quant == "f16" or not self.info.get("kv_incompatible"):
                raise
            self._launch(model, replace(config, kv_quant="f16"), layers, **options)
            self.info["kv_fallback"] = "f16"

    def generate(self, messages, emit=lambda _: None, benchmark=False, evaluation=False):
        if not self.process or self.process.poll() is not None:
            raise RuntimeError("Selecione um modelo com /usar N")
        params = dict(
            messages=messages,
            stream=True,
            stream_options={"include_usage": True},
            temperature=0.35,
            max_tokens=int(os.getenv("SOL_TOKENS", "1024")),
        )
        if benchmark or evaluation:
            params.update(temperature=0, seed=42, cache_prompt=False)
            params["max_tokens"] = 128 if benchmark else 512
        req = self.request("/v1/chat/completions", json.dumps(params).encode())
        self.stats = {}
        self.idle.clear()
        start = time.monotonic()
        try:
            with HTTP.open(req, timeout=900) as response:
                self._response = response
                return consume(response, emit, self.stats, start, self.cancelled)
        except Exception:
            if self.cancelled.is_set():
                raise Cancelled() from None
            raise
        finally:
            self._response = None
            self.idle.set()

    def embed(self, texts):
        if not texts or not self.process or self.process.poll() is not None:
            return None
        payload = json.dumps({"input": texts}).encode("utf-8")
        try:
            with HTTP.open(self.request("/v1/embeddings", payload), timeout=60) as r:
                data = json.load(r).get("data") or []
            ordered = sorted(data, key=lambda item: item.get("index", 0))
            vectors = [item.get("embedding") for item in ordered]
            if len(vectors) != len(texts) or not all(
                isinstance(v, list) and v for v in vectors
            ):
                return None
            return vectors
        except (OSError, ValueError, KeyError, TypeError):
            return None
