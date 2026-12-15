import ctypes as c
import os
import platform
import re
import threading
import time
from collections import deque
from pathlib import Path

MiB = 1024**2


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def cpu_load(old, new):
    total = sum(new) - sum(old)
    idle = sum(new[3:5]) - sum(old[3:5])
    return max(0, min(100, round(100 * (1 - idle / total)))) if total > 0 else None


def rates(old, new, seconds):
    return tuple(round(max(0, b - a) * 512 / MiB / seconds, 2) for a, b in zip(old, new))


def usb_path(part):
    if not re.fullmatch(r"sd[a-z]+2", part):
        return None
    p = Path("/sys/class/block", part).resolve()
    if any(re.fullmatch(r"usb\d+", parent.name) for parent in p.parents):
        return p.parent


def rss(pid):
    match = re.search(r"VmRSS:\s+(\d+)", read(f"/proc/{pid}/status"))
    return round(int(match[1]) / 1024, 1) if match else None


class Util(c.Structure):
    _fields_ = [("gpu", c.c_uint), ("memory", c.c_uint)]


class Vram(c.Structure):
    _fields_ = [(n, c.c_ulonglong) for n in ("total", "free", "used")]


class GPU:
    def __init__(self):
        self.lib = None
        self.device = c.c_void_p()
        try:
            lib = c.CDLL("libnvidia-ml.so.1")
            if lib.nvmlInit_v2() == 0:
                if lib.nvmlDeviceGetHandleByIndex_v2(0, c.byref(self.device)) == 0:
                    self.lib = lib
                else:
                    lib.nvmlShutdown()
        except (OSError, AttributeError):
            pass

    def close(self):
        if self.lib:
            self.lib.nvmlShutdown()
            self.lib = None

    def sample(self, slow=True):
        if not self.lib:
            return {}
        result = {}
        for key, name, value, args in [
            ("gpu", "UtilizationRates", Util(), ()),
            ("vram", "MemoryInfo", Vram(), ()),
            ("temp", "Temperature", c.c_uint(), (0,)),
            ("watts", "PowerUsage", c.c_uint(), ()),
            ("name", "Name", c.create_string_buffer(96), ()),
            ("clock", "ClockInfo", c.c_uint(), (0,)),
            ("mem_clock", "ClockInfo", c.c_uint(), (2,)),
            ("fan", "FanSpeed", c.c_uint(), ()),
            ("pstate", "PerformanceState", c.c_uint(), ()),
        ]:
            if not slow and key in ("name", "clock", "mem_clock", "fan", "pstate"):
                continue
            fn = getattr(self.lib, "nvmlDeviceGet" + name, None)
            params = (value, 96) if key == "name" else (*args, c.byref(value))
            if not fn or fn(self.device, *params):
                continue
            if key == "gpu":
                result[key] = value.gpu
            elif key == "vram":
                for attr in ("used", "total", "free"):
                    result["vram_" + attr] = round(getattr(value, attr) / MiB)
            elif key == "name":
                result[key] = value.value.decode(errors="replace")
            else:
                result[key] = round(value.value / 1000, 1) if key == "watts" else value.value
        return result


class Monitor:
    def __init__(self, root, engine):
        self.root, self.engine = root, engine
        self.enabled = threading.Event()
        self.exit = threading.Event()
        self.samples = deque(maxlen=60)
        self.usb = usb_path(os.getenv("SOL_PART", ""))
        self.previous = {}
        self.io = None
        self.gpu = None
        self.thread = threading.Thread(target=self.run, daemon=True)

    @property
    def latest(self):
        return self.samples[-1] if self.samples else {}

    def sample(self):
        if self.gpu is None:
            self.gpu = GPU()
        slow = not self.samples or time.monotonic() - self.latest.get("slow", 0) >= 1.99
        data = self.gpu.sample(slow)
        if not slow:
            for key in ("slow", "name", "clock", "mem_clock", "fan", "pstate"):
                if key in self.latest:
                    data[key] = self.latest[key]
        else:
            data["slow"] = time.monotonic()
        for line in read("/proc/stat").splitlines():
            fields = line.split()
            if not fields or not fields[0].startswith("cpu"):
                break
            name = fields[0]
            counters = list(map(int, fields[1:9]))
            if name in self.previous:
                data[name] = cpu_load(self.previous[name], counters)
            self.previous[name] = counters
        data["loadavg"] = read("/proc/loadavg").split(" ")[0] or "N/D"
        mhz = re.search(r"cpu MHz\s*:\s*([\d.]+)", read("/proc/cpuinfo"))
        if mhz:
            data["mhz"] = round(float(mhz[1]))
        for sensor in Path("/sys/class/hwmon").glob("hwmon*"):
            if read(sensor / "name") == "k10temp":
                value = read(sensor / "temp1_input")
                if value.isdigit():
                    data["cpu_temp"] = round(int(value) / 1000, 1)
        mem = dict(re.findall(r"^(\w+):\s+(\d+)", read("/proc/meminfo"), re.M))
        for key in ("MemTotal", "MemAvailable", "Cached", "SwapTotal"):
            if key in mem:
                data[key] = round(int(mem[key]) / 1024)
        if "MemTotal" in data and "MemAvailable" in data:
            data["ram"] = data["MemTotal"] - data["MemAvailable"]
        data["ui"] = rss(os.getpid())
        proc = self.engine.process
        if proc:
            data["engine"] = rss(proc.pid)
        fs = os.statvfs(self.root)
        data["size"] = round(fs.f_blocks * fs.f_frsize / MiB)
        data["free"] = round(fs.f_bavail * fs.f_frsize / MiB)
        data["used"] = round((fs.f_blocks - fs.f_bfree) * fs.f_frsize / MiB)
        if self.usb:
            size = read(self.usb / "size")
            if size.isdigit():
                data["physical"] = round(int(size) / 2048)
                partitions = [read(p / "size") for p in self.usb.glob(self.usb.name + "[0-9]*")]
                if partitions and all(s.isdigit() for s in partitions):
                    data["outside"] = round((int(size) - sum(map(int, partitions))) / 2048)
            fields = read(self.usb / "stat").split()
            if len(fields) >= 7:
                now = time.monotonic()
                io = (int(fields[2]), int(fields[6]))
                data["read_total"], data["write_total"] = [round(n / 2048) for n in io]
                if self.io:
                    data["read"], data["write"] = rates(self.io[1], io, now - self.io[0])
                self.io = (now, io)
        return data

    def run(self):
        # Prefer gaps between requests without starving sensors during long answers.
        if hasattr(os, "nice"):
            os.nice(8)
        tick = time.monotonic()
        try:
            while not self.exit.is_set():
                self.enabled.wait()
                if self.exit.is_set():
                    break
                tick = max(time.monotonic(), tick)
                self.engine.idle.wait(0.45)
                if not self.enabled.is_set() or self.exit.is_set():
                    continue
                try:
                    self.samples.append(self.sample())
                except (OSError, ValueError, AttributeError):
                    self.samples.append({})
                tick += 1
                self.exit.wait(max(0, tick - time.monotonic()))
                if not self.enabled.is_set():
                    self.previous.clear()
                    self.io = None
        finally:
            if self.gpu:
                self.gpu.close()

    def close(self):
        self.exit.set()
        self.enabled.set()
        self.thread.join(3)


def hardware():
    match = re.search(r"model name\s*:\s*(.*)", read("/proc/cpuinfo"))
    return match[1] if match else platform.machine()


def vram_info():
    gpu = GPU()
    try:
        data = gpu.sample(slow=False)
        if "vram_free" in data and "vram_total" in data:
            return data["vram_free"], data["vram_total"]
        return None, None
    finally:
        gpu.close()
