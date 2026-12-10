"""Small Windows helpers: start at sign-in, starting Ollama, one copy at a time."""
from __future__ import annotations

import logging
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import requests

log = logging.getLogger(__name__)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "Mail Cleaner"


def launch_command() -> str:
    """Command that starts the tray app without a console window."""
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    return f'"{pythonw if pythonw.exists() else exe}" -m mailcleaner tray'


def start_at_login() -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, RUN_VALUE)
            return True
    except OSError:
        return False


def set_start_at_login(on: bool) -> None:
    if sys.platform != "win32":
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass


def ollama_up(url: str) -> bool:
    try:
        return requests.get(url.rstrip("/") + "/api/tags", timeout=3).ok
    except Exception:
        return False


def ensure_ollama(url: str, wait_seconds: int = 60) -> bool:
    """Start `ollama serve` hidden if Ollama isn't answering. Returns True once it answers."""
    if ollama_up(url):
        return True
    exe = shutil.which("ollama")
    if exe is None and sys.platform == "win32":
        guess = Path.home() / "AppData" / "Local" / "Programs" / "Ollama" / "ollama.exe"
        exe = str(guess) if guess.exists() else None
    if exe is None:
        log.warning("Ollama isn't installed or not on PATH; checks will retry until it's reachable.")
        return False
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen([exe, "serve"], creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(wait_seconds // 2):
        time.sleep(2)
        if ollama_up(url):
            return True
    return False


def already_running(port: int) -> bool:
    """True if something (another Mail Cleaner) already answers on our dashboard port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


FIREWALL_RULE = "Mail Cleaner dashboard"  # created by the installer when "Phone and other computers" is ticked


def firewall_open() -> bool | None:
    """True/False on Windows (is the installer's inbound rule present and enabled?), None elsewhere."""
    if sys.platform != "win32":
        return None
    try:
        out = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={FIREWALL_RULE}"],
                             capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return FIREWALL_RULE in out and bool(re.search(r"Enabled:\s+Yes", out))


def lan_addresses() -> list[str]:
    """This computer's private network addresses (what a phone on the same Wi-Fi would use)."""
    found: list[str] = []
    try:  # the address of the interface that routes outward; UDP connect sends nothing
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 80))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    private = re.compile(r"^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)")
    out = []
    for a in found:
        if private.match(a) and a not in out:
            out.append(a)
    return out
