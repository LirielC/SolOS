import os
import queue
import textwrap
import time
from collections import deque
from functools import lru_cache

from . import VERSION
from .app import HELP, App, stats
from .database import clean


def classic(app):
    print(f"SolOS {VERSION} | /idioma /ajuda /modelos /monitor /autotune /stats /sair")
    app.worker.start()
    waiting = True
    while True:
        try:
            if not waiting:
                cmd = input("Você > ").strip()
                app.submit(cmd)
                if cmd == "/sair":
                    break
                waiting = True
            try:
                kind, text = app.events.get(timeout=0.2)
            except queue.Empty:
                if not app.worker.is_alive():
                    break
                continue
            if kind == "delta":
                print(text, end="", flush=True)
            elif kind == "finish":
                print("\n" + stats(app.engine))
                if text:
                    print("Fontes · " + text)
            elif kind in ("line", "state"):
                print(text)
            elif kind == "ready":
                waiting = False
        except EOFError:
            app.submit("/sair")
            break
        except KeyboardInterrupt:
            if waiting:
                app.engine.cancel()
            else:
                print("\n/sair para desligar")
    app.worker.join()


@lru_cache(maxsize=256)
def wrap(line, width):
    return textwrap.wrap(line, width, replace_whitespace=False, drop_whitespace=False) or [""]


def panel(data):
    def value(k, unit=""):
        return str(data[k]) + unit if data.get(k) is not None else "N/D"

    def bar(k, maximum=100):
        if data.get(k) is None or not maximum:
            return "- " * 12
        count = min(24, max(0, round(24 * data[k] / maximum)))
        return "█" * count + "─" * (24 - count)

    return [
        "HARDWARE   /   1 Hz",
        value("name") if data.get("name") else "GPU indisponível",
        "GPU       " + value("gpu", "%"),
        bar("gpu"),
        value("temp", " °C") + "   " + value("watts", " W"),
        "VRAM      " + value("vram_used") + " / " + value("vram_total"),
        bar("vram_used", data.get("vram_total")),
        "Livre     " + value("vram_free", " MiB"),
        "",
        "CPU       " + value("cpu", "%"),
        bar("cpu"),
        value("mhz", " MHz") + "   " + value("cpu_temp", " °C"),
        "",
        "RAM       " + value("ram") + " / " + value("MemTotal"),
        bar("ram", data.get("MemTotal")),
        "Livre     " + value("MemAvailable", " MiB"),
        "",
        "DADOS     " + value("used") + " / " + value("size"),
        bar("used", data.get("size")),
        "Livre     " + value("free", " MiB"),
        "USB       " + value("physical", " MiB"),
        "L " + value("read") + "  E " + value("write") + " MiB/s",
        "",
        "Memória e disco em MiB",
        "Detalhes · /status",
    ]


def actions(app, number):
    if number == 2:
        return "MODELOS", [(p.name, f"/usar {i}") for i, p in enumerate(app.models, 1)]
    if number == 4:
        return "DESEMPENHO", [
            ("Métricas do hardware", "/status"),
            ("Última geração", "/stats"),
            ("Benchmark atual", "/benchmark"),
            ("Qwen3 8B: chat curto, conversa longa e documentos", "/benchmark qwen3"),
            ("Qwen3 8B: contexto 4K vs. 8K", "/benchmark contexto"),
            ("Qwen3 8B: carga no boot vs. recarga", "/benchmark carga"),
            ("Autotune rápido (camadas + threads)", "/autotune rapido"),
            ("Comparar CPU, híbrido e máximo", "/benchmark comparar"),
            ("Comparar monitor desligado e ligado", "/benchmark monitor"),
            ("Resultados anteriores", "/resultados"),
        ]
    if number == 5:
        return "DOCUMENTOS", [
            ("Listar documentos", "/docs"),
            ("Reconstruir índice", "/indexar"),
            ("Alternar busca local", "/rag"),
        ]
    return "CONFIGURAÇÕES", [
        ("Perfil do modelo", "/config"),
        ("Auto VRAM (/camadas auto)", "/camadas auto"),
        ("Idioma automático / Auto", "/idioma auto"),
        ("Português do Brasil", "/idioma pt"),
        ("English", "/language en"),
        ("Nova conversa / New chat", "/novo"),
        ("Tema âmbar", "/tema ambar"),
        ("Tema monocromático", "/tema mono"),
        ("Iniciar em Classic", "/modo classic"),
        ("Iniciar com dashboard", "/modo tui"),
    ]


def dashboard(root):
    import curses

    os.environ.setdefault("ESCDELAY", "35")
    try:
        curses.wrapper(screen, App(root), curses)
    except curses.error as exc:
        raise RuntimeError(str(exc)) from exc


def screen(win, app, c):
    c.raw()
    win.keypad(True)
    win.timeout(65)
    colors = c.has_colors()
    if colors:
        for i, color in enumerate([c.COLOR_YELLOW, c.COLOR_GREEN, c.COLOR_RED, c.COLOR_CYAN], 1):
            c.init_pair(i, color, c.COLOR_BLACK)
    buf = deque(maxlen=240)
    typed = ""
    pos = 0
    scroll = 0
    busy = True
    confirm = False
    visible = True
    theme = "ambar"
    state = "Iniciando"
    overlay = ""
    menu = []
    selected = 0
    response = ""
    dirty = True
    last = 0
    last_size = None
    previous = 0
    app.worker.start()
    try:
        while True:
            while not app.events.empty():
                kind, text = app.events.get()
                dirty = True
                if kind == "watch":
                    visible = text == "1"
                elif kind == "theme":
                    theme = text
                elif kind == "delta":
                    state = "Gerando"
                    response += text
                elif kind == "line":
                    if response:
                        buf.append("Sol · " + response)
                        response = ""
                    buf.append(text)
                elif kind == "finish":
                    buf.append("Sol · " + response)
                    response = ""
                    if text:
                        buf.append("Fontes · " + text)
                elif kind == "ready":
                    busy = False
                    if app.preference is not None:
                        app.submit("/save-monitor")
                        busy = True
                    state = "Pronto" if app.ready() else "Sem modelo"
                elif kind == "state":
                    state = text
            if not app.worker.is_alive():
                raise RuntimeError("Serviço encerrado")
            h, w = win.getmaxyx()
            now = time.monotonic()
            if (dirty and now - last >= 1 / 15) or now - last >= 1 or last_size != (h, w):
                last_size = h, w
                last, dirty = now, False
                win.erase()

                def put(y, x, s, style=0, limit=None, h=h, w=w, theme=theme):
                    if 0 <= y < h and 0 <= x < w - 1:
                        attr = c.color_pair(style) if colors and theme != "mono" else 0
                        try:
                            win.addnstr(
                                y,
                                x,
                                clean(s).replace("\n", " ").expandtabs(2),
                                min(w - x - 1, limit or w),
                                attr | (c.A_BOLD if style else 0),
                            )
                        except c.error:
                            pass

                wide = visible and w >= 100 and h >= 28
                compact = visible and not wide and w >= 80
                width = max(8, w - 35 if wide else w - 4)
                info = app.engine.info
                title = app.current.name if app.current else "SolOS"
                put(
                    0,
                    1,
                    f"SolOS {VERSION}   /   OFFLINE   /   " + info.get("backend", "N/D") + "   " + title,
                    1,
                    w - 13,
                )
                put(0, w - 10, time.strftime("%H:%M:%S"), 2)
                put(1, 1, "─" * (w - 2), 1)
                if wide:
                    for i, line in enumerate(panel(app.monitor.latest)[: h - 4]):
                        put(i + 2, w - 31, "│", 1)
                        put(i + 2, w - 29, line, 1 if i in (0, 3, 6, 10, 14, 18) else 0)
                if compact:
                    data = app.monitor.latest
                    put(
                        2,
                        1,
                        "GPU {}%  CPU {}%  RAM {} MiB  VRAM {} MiB  Dados livres {} MiB".format(
                            *(data.get(k, "—") for k in ("gpu", "cpu", "ram", "vram_used", "free"))
                        ),
                        1,
                    )
                top = 3 if compact else 2
                height = max(1, h - top - 5)
                lines = []
                code = False
                entries = (
                    [overlay]
                    if overlay
                    else list(buf) + (["Sol · " + response + " _"] if response else [])
                )
                if menu:
                    offset = max(0, selected - max(1, height - 6))
                    entries = [
                        overlay
                        + "\n\n"
                        + "\n".join(
                            (" > " if n == selected else "   ") + label[: max(1, width - 4)]
                            for n, (label, _) in enumerate(menu)
                            if offset <= n < offset + max(1, height - 5)
                        )
                        + "\n\nSetas · Enter seleciona · Esc volta"
                    ]
                for entry in entries:
                    for line in entry.splitlines():
                        if line.startswith(chr(96) * 3):
                            code = not code
                        style = (
                            4
                            if code
                            else 3
                            if line.startswith("Erro")
                            else 1
                            if line.startswith("Você")
                            else 2
                            if line.startswith("Sol ·")
                            else 0
                        )
                        chunks = (
                            wrap.__wrapped__(line, width)
                            if response and entry == entries[-1]
                            else wrap(line, width)
                        )
                        lines.extend((s, style) for s in chunks)
                    lines.append(("", 0))
                if scroll and not overlay:
                    scroll += max(0, len(lines) - previous)
                previous = len(lines)
                scroll = min(scroll, max(0, len(lines) - height))
                end = len(lines) - scroll
                for i, (line, style) in enumerate(lines[max(0, end - height) : end]):
                    put(i + top, 2, line, style, width)
                put(h - 5, 1, "─" * width, 1)
                put(h - 4, 1, stats(app.engine), 4, width)
                put(
                    h - 3,
                    1,
                    "Desligar? S / N" if confirm else state + ("   Esc cancela" if busy else ""),
                    3 if confirm else 2,
                    width,
                )
                start = max(0, pos - max(1, width - 10))
                put(h - 2, 1, "> " + typed[start:], 0, width)
                put(
                    h - 1,
                    1,
                    "F1 Ajuda   F2 Modelos   F3 Monitor   F4 Desempenho   F5 Docs   F6 Config   F10 Sair",
                    1,
                )
                try:
                    c.curs_set(0 if busy or confirm or overlay else 1)
                    win.move(h - 2, min(w - 1, 3 + pos - start))
                except c.error:
                    pass
                win.refresh()
            try:
                key = win.get_wch()
            except c.error:
                continue
            dirty = True
            if confirm:
                confirm = False
                if key in ("s", "S"):
                    break
                continue
            if key in ("\x1b", "\x03"):
                if overlay:
                    overlay = ""
                    menu = []
                elif busy:
                    app.engine.cancel()
                    state = "Cancelando"
                else:
                    typed, pos = "", 0
                continue
            if key == c.KEY_PPAGE:
                scroll += max(1, h // 2)
                continue
            if key == c.KEY_NPAGE:
                scroll = max(0, scroll - max(1, h // 2))
                continue
            if key == c.KEY_F1:
                menu = []
                overlay = "" if overlay else HELP
                scroll = 0
                continue
            if busy:
                if key == c.KEY_F3 and not state.startswith(("Benchmark", "Aquecendo")):
                    visible = not visible
                    app.preference = visible
                    if visible:
                        app.monitor.enabled.set()
                    else:
                        app.monitor.enabled.clear()
                continue
            panels = {c.KEY_F2: 2, c.KEY_F4: 4, c.KEY_F5: 5, c.KEY_F6: 6}
            if key in panels:
                overlay, menu = actions(app, panels[key])
                if not menu:
                    overlay += "\nNenhum GGUF encontrado"
                scroll = selected = 0
                continue
            if menu and key in (c.KEY_UP, c.KEY_DOWN):
                selected = (selected + (1 if key == c.KEY_DOWN else -1)) % len(menu)
                continue
            overlay = ""
            cmd = {
                c.KEY_F3: "/monitor",
                c.KEY_F10: "/sair",
            }.get(key)
            if menu and key in ("\r", "\n", c.KEY_ENTER):
                cmd = menu[selected][1]
            elif key in ("\r", "\n", c.KEY_ENTER):
                cmd = typed.strip()
                typed, pos = "", 0
            elif key in (c.KEY_BACKSPACE, "\x7f", "\b") and pos:
                typed = typed[: pos - 1] + typed[pos:]
                pos -= 1
            elif key == c.KEY_DC:
                typed = typed[:pos] + typed[pos + 1 :]
            elif key == c.KEY_LEFT:
                pos = max(0, pos - 1)
            elif key == c.KEY_RIGHT:
                pos = min(len(typed), pos + 1)
            elif isinstance(key, str) and key.isprintable() and len(typed) < 8192:
                typed = typed[:pos] + key + typed[pos:]
                pos += 1
            menu = []
            if cmd == "/sair":
                confirm = True
            elif cmd:
                if not cmd.startswith("/"):
                    buf.append("Você · " + cmd)
                scroll = 0
                busy = True
                app.submit(cmd)
    finally:
        if busy:
            app.engine.cancel()
        while app.worker.is_alive():
            if not busy:
                app.submit("/sair")
                app.worker.join()
                break
            try:
                busy = app.events.get(timeout=0.2)[0] != "ready"
            except queue.Empty:
                pass
