"""System tray icon: one-click start/pause, GPU switch, open dashboard, quit."""
from __future__ import annotations

import logging
import threading
import webbrowser
from datetime import datetime

from . import winutil
from .icons import make_icon

log = logging.getLogger(__name__)

LABELS = {"running": "Running", "paused": "Paused", "cpu": "Running on CPU only", "error": "Needs attention"}


def status_line(st: dict) -> str:
    label = LABELS.get(st["state"], st["state"])
    if st.get("busy"):
        return f"{label} · checking mail now"
    if st.get("next_check"):
        nxt = datetime.fromisoformat(st["next_check"]).astimezone()
        return f"{label} · next check {nxt:%I:%M %p}".replace(" 0", " ")
    return label


def run_tray(service, url: str, on_quit) -> None:
    import pystray
    from pystray import Menu, MenuItem as Item

    state = {"last": None}

    def open_dashboard(icon=None, item=None):
        webbrowser.open(url)

    def toggle_pause(icon, item):
        service.resume() if service.paused else service.pause()

    def toggle_gpu(icon, item):
        threading.Thread(target=service.set_gpu, args=(not service.status()["use_gpu"],), daemon=True).start()

    def free_gpu(icon, item):
        threading.Thread(target=service.free_gpu, daemon=True).start()

    def toggle_startup(icon, item):
        winutil.set_start_at_login(not winutil.start_at_login())

    def quit_app(icon, item):
        icon.stop()
        on_quit()

    menu = Menu(
        Item(lambda item: status_line(service.status()), None, enabled=False),
        Menu.SEPARATOR,
        Item(lambda item: "Resume checking" if service.paused else "Pause checking", toggle_pause),
        Item("Check now", lambda icon, item: service.check_now(), enabled=lambda item: not service.paused),
        Item("Use GPU", toggle_gpu, checked=lambda item: service.status()["use_gpu"]),
        Item("Free GPU memory now", free_gpu),
        Menu.SEPARATOR,
        Item("Open dashboard", open_dashboard, default=True),
        Item("Start when I sign in", toggle_startup, checked=lambda item: winutil.start_at_login()),
        Menu.SEPARATOR,
        Item("Quit Mail Cleaner", quit_app),
    )
    icon = pystray.Icon("MailCleaner", make_icon("running"), "Mail Cleaner", menu)

    def refresh():
        try:
            st = service.status()
            key = (st["state"], st["busy"], st["next_check"])
            if key != state["last"]:
                state["last"] = key
                icon.icon = make_icon(st["state"])
                icon.title = f"Mail Cleaner: {status_line(st)}"
                icon.update_menu()
        except Exception:
            log.debug("tray refresh failed", exc_info=True)

    service.listeners.append(refresh)

    def ticker():
        while icon.visible or not state.get("started"):
            refresh()
            threading.Event().wait(15)

    def setup(icon):
        icon.visible = True
        state["started"] = True
        refresh()
        threading.Thread(target=ticker, daemon=True).start()

    icon.run(setup=setup)
