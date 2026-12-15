"""Boot a disposable copy twice on QEMU, with no host disks or network."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

stage = Path(os.getenv("SOL_BUILD", Path.home() / "solbuild")) / "stage/usr"
local = (stage / "bin/qemu-system-x86_64").exists()
share = stage / "share" if local else Path("/usr/share")
env = dict(os.environ)
if local:
    env.update(QEMU_MODULE_DIR=str(stage / "lib/x86_64-linux-gnu/qemu"),
               LD_LIBRARY_PATH=str(stage / "lib/x86_64-linux-gnu"))


def boot(disk, commands):
    args = [str(stage / "bin/qemu-system-x86_64") if local else "qemu-system-x86_64",
            "-cpu", "max", "-machine", "q35", "-m", "2048", "-smp", "2",
            "-L", str(share / "seabios"), "-L", str(share / "qemu"),
            "-drive", f"if=pflash,format=raw,readonly=on,file={share}/OVMF/OVMF_CODE_4M.fd",
            "-drive", f"if=pflash,format=raw,snapshot=on,file={share}/OVMF/OVMF_VARS_4M.fd",
            "-device", "qemu-xhci", "-drive", f"file={disk},if=none,id=u,format=raw",
            "-device", "usb-storage,drive=u", "-nic", "none", "-display", "none",
            "-serial", "stdio", "-no-reboot"]
    import selectors
    import time
    with subprocess.Popen(args, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as proc:
        buf = bytearray()
        deadline = time.monotonic() + 180
        try:
            with selectors.DefaultSelector() as sel:
                sel.register(proc.stdout, selectors.EVENT_READ)
                while time.monotonic() < deadline:
                    if not sel.select(1):
                        continue
                    chunk = os.read(proc.stdout.fileno(), 4096)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    if commands and "Você > ".encode() in buf:
                        proc.stdin.write(commands.encode())
                        proc.stdin.flush()
                        commands = ""
                assert not commands and proc.wait(5) == 0
                assert b"Power down" in buf and b"Pronto test.gguf" in buf
                return buf.decode(errors="replace")
        except Exception:
            print(buf[-1500:].decode(errors="replace"))
            proc.kill()
            raise


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        image = shutil.copyfile(sys.argv[1], Path(tmp) / "test.img")
        first = boot(image, "/modelos\nOla\n/sair\n")
        assert "1 test.gguf" in first and "tok/s" in first
        print("Boot UEFI e geração OK", flush=True)
        second = boot(image, "/historico\n/sair\n")
        assert "Você · Ola" in second.splitlines(), second[-500:]
        print("Histórico após reinicialização OK")
