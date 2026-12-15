import json
import os
import re
import secrets
import struct
import subprocess
import threading
import time
from dataclasses import dataclass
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

    def __post_init__(self):
        if not (
            0 <= self.layers <= 999 and 1 <= self.threads <= 128 and 128 <= self.context <= 131072
        ):
            raise ValueError("Camadas 0–999, threads 1–128, contexto 128–131072")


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


def gguf_layers(model):
    try:
        with model.open("rb") as f:
            hdr = f.read(24)
            if len(hdr) != 24 or hdr[:4] != b"GGUF":
                return None
            version, _, kv_count = struct.unpack("<IQQ", hdr[4:])
            if version not in (2, 3) or kv_count > 65536:
                return None
            for _ in range(kv_count):
                raw_klen = f.read(8)
                if len(raw_klen) != 8:
                    return None
                klen = struct.unpack("<Q", raw_klen)[0]
                if klen > 4096:
                    return None
                key = f.read(klen).decode("utf-8", errors="ignore")
                raw_t = f.read(4)
                if len(raw_t) != 4:
                    return None
                vtype = struct.unpack("<I", raw_t)[0]
                val = _read_gguf_val(f, vtype)
                if key.endswith(".block_count") and isinstance(val, int) and val > 0:
                    return val + 1
    except (OSError, EOFError, ValueError, struct.error):
        return None
    return None


def estimate_layers(model, context, free_mib, total_layers=None):
    if free_mib is None or free_mib <= 0:
        return 0
    try:
        model_mib = model.stat().st_size / (1024**2)
    except OSError:
        return 0
    if model_mib <= 0:
        return 0
    reserve = max(640, round(free_mib * 0.10))
    kv_mib = max(64, round(context * 0.08))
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

    def cancel(self):
        self.cancelled.set()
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
            allocation = re.search(r"CUDA[0-9]+ model buffer size\s*=\s*([0-9.]+)", line)
            if allocation and float(allocation[1]) > 0:
                cuda = True
                info["backend"] = "CUDA"
            if total and (allocation or match):
                info["layers"] = f"{actual if cuda else 0}/{total}"
            context = re.search(r"n_ctx_slot = (\d+)", line)
            if context:
                info["ctx"] = int(context[1])
            if "no usable GPU" in line or "no CUDA-capable device" in line:
                info["backend"] = "CPU"
            low = line.lower()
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

    def _launch(self, model, config, layers):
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
            "off",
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
            "--parallel",
            "1",
            "--verbosity",
            "4",
            "--host",
            "127.0.0.1",
            "--port",
            "8080",
        ]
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
                    raise RuntimeError("Falha ao carregar. Tente /camadas 0 ou outro GGUF.")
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

    def start(self, model, layers, vram_mib=None):
        config = layers if isinstance(layers, Config) else Config(int(layers))
        with model.open("rb") as f:
            if f.read(4) != b"GGUF":
                raise ValueError("Cabeçalho GGUF inválido")
        if not config.auto:
            self._launch(model, config, config.layers)
            return
        total_layers = gguf_layers(model)
        free_mib = vram_info()[0] if vram_mib is None else vram_mib
        target = estimate_layers(model, config.context, free_mib, total_layers)
        fallback = False
        while True:
            try:
                self._launch(model, config, target)
                self.info["auto"] = True
                self.info["requested_layers"] = target
                if fallback:
                    self.info["oom_fallback"] = True
                return
            except RuntimeError:
                if self.cancelled.is_set():
                    raise
                nxt = _step_down_layers(target, total_layers)
                if nxt is None:
                    raise
                fallback = True
                target = nxt

    def generate(self, messages, emit=lambda _: None, benchmark=False):
        if not self.process or self.process.poll() is not None:
            raise RuntimeError("Selecione um modelo com /usar N")
        params = dict(
            messages=messages,
            stream=True,
            stream_options={"include_usage": True},
            temperature=0.35,
            max_tokens=int(os.getenv("SOL_TOKENS", "1024")),
        )
        if benchmark:
            params.update(temperature=0, seed=42, cache_prompt=False, max_tokens=128)
        req = self.request("/v1/chat/completions", json.dumps(params).encode())
        self.stats = {}
        self.idle.clear()
        start = time.monotonic()
        try:
            with HTTP.open(req, timeout=900) as response:
                return consume(response, emit, self.stats, start, self.cancelled)
        except Exception:
            if self.cancelled.is_set():
                raise Cancelled() from None
            raise
        finally:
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
