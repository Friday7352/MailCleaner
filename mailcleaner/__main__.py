"""Mail Cleaner entry point.

  python -m mailcleaner              same as `tray`
  python -m mailcleaner tray         tray icon + dashboard + mail checking (what the shortcut runs)
  python -m mailcleaner serve        dashboard + mail checking, no tray icon
  python -m mailcleaner run-once     check mail once and exit
  python -m mailcleaner import-v1 PATH
  python -m mailcleaner set-password       reset the dashboard password
  python -m mailcleaner quarantine-count   (used by the uninstaller)
  python -m mailcleaner test-model
"""
from __future__ import annotations

import argparse
import getpass
import logging
import re
import sys
import threading
import webbrowser
from logging.handlers import RotatingFileHandler

from . import auth, migrate, paths, runtime, winutil
from .db import Database
from .vault import SecretStore

log = logging.getLogger("mailcleaner")
SESSION_KEY = "session_key"


def setup_logging(data) -> None:
    logs = paths.log_dir(data)
    logs.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    handlers = [RotatingFileHandler(logs / "mailcleaner.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")]
    if sys.stdout is not None:  # pythonw has no console
        handlers.append(logging.StreamHandler(sys.stdout))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in handlers:
        h.setFormatter(fmt)
    root.handlers[:] = handlers
    for noisy in ("googleapiclient.discovery_cache", "urllib3", "httpx", "msal", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def boot():
    """Open the data folder, upgrade the database, and import a v1 setup if there is one."""
    data = paths.data_dir()
    data.mkdir(parents=True, exist_ok=True)
    setup_logging(data)
    db = Database(paths.db_path(data))
    db.init()
    vault = SecretStore(paths.secrets_path(data))
    if not vault.get(SESSION_KEY):
        vault.set(SESSION_KEY, auth.new_session_key())
    apply_installer_choices(db, data)
    result = migrate.run_marker_import(db, vault, paths.import_marker(data))
    # Fall back to looking for v1 ourselves if there was no marker or the marker import failed.
    if (result is None or "error" in result) and not db.mailboxes():
        v1 = migrate.find_v1()
        if v1:
            migrate.import_v1(v1, db, vault)
    return db, vault


MODEL_NAME = re.compile(r"^[\w.\-/]+(:[\w.\-]+)?$")


def apply_installer_choices(db, data) -> None:
    """Choices made in the installer, handed over as small files in the data folder and removed once read:
    allow_network.txt ("1"/"0", the "Phone and other computers" checkbox) and model.txt (the AI model page)."""
    checks = {"allow_network.txt": ("allow_network", lambda v: v in ("0", "1")),
              "model.txt": ("model", lambda v: bool(MODEL_NAME.match(v)))}
    for name, (key, ok) in checks.items():
        marker = data / name
        if not marker.is_file():
            continue
        try:
            value = marker.read_text(encoding="utf-8-sig").strip()
            if ok(value):
                db.set_setting(key, value)
                log.info("Installer choice applied: %s = %s", key, value)
            marker.unlink()
        except OSError as e:
            log.warning("Couldn't read the installer's choice in %s: %s", name, e)


apply_network_choice = apply_installer_choices  # older name, kept for callers


def bind_host(db) -> str:
    """All addresses when other devices are allowed, otherwise only this computer."""
    return "0.0.0.0" if runtime.get_bool(db, "allow_network") else "127.0.0.1"


def make_server(service, host: str, port: int):
    import uvicorn
    from .web.app import create_app
    config = uvicorn.Config(create_app(service), host=host, port=port, log_level="warning", log_config=None)
    return uvicorn.Server(config)


def cmd_tray(db, vault, headless: bool = False) -> int:
    from .service import Service
    port = int(runtime.get(db, "dashboard_port"))
    url = f"http://localhost:{port}"
    if winutil.already_running(port):
        log.info("Mail Cleaner is already running; opening the dashboard.")
        webbrowser.open(url)
        return 0
    threading.Thread(target=winutil.ensure_ollama, args=(runtime.get(db, "ollama_url"),), daemon=True).start()
    service = Service(db, vault)
    server = make_server(service, bind_host(db), port)
    service.start()
    log.info("Mail Cleaner %s: dashboard on port %s", "headless" if headless else "tray", port)
    if headless:
        server.run()
        service.stop()
        return 0
    thread = threading.Thread(target=server.run, name="dashboard", daemon=True)
    thread.start()
    from .tray import run_tray

    def on_quit():
        service.stop()
        server.should_exit = True

    first_run = service.status()["setup_needed"] or not vault.get(migrate.PASSWORD_KEY)
    if first_run:
        threading.Timer(2.0, webbrowser.open, args=(url,)).start()
    run_tray(service, url, on_quit)
    thread.join(timeout=5)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mailcleaner", description="Quarantine and file email with a local AI model.")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("tray", help="tray icon, dashboard and mail checking (default)")
    sub.add_parser("serve", help="dashboard and mail checking without a tray icon")
    r = sub.add_parser("run-once", help="check mail once and exit")
    r.add_argument("--mailbox")
    i = sub.add_parser("import-v1", help="import a v1 config.toml folder")
    i.add_argument("path")
    sub.add_parser("set-password", help="set a new dashboard password")
    sub.add_parser("quarantine-count", help="print how many emails are in Quarantine")
    sub.add_parser("test-model", help="check the AI with four sample emails")
    args = ap.parse_args(argv)

    db, vault = boot()
    cmd = args.cmd or "tray"
    if cmd == "tray":
        return cmd_tray(db, vault)
    if cmd == "serve":
        return cmd_tray(db, vault, headless=True)
    if cmd == "import-v1":
        print(migrate.import_v1(args.path, db, vault))
        return 0
    if cmd == "set-password":
        pw = getpass.getpass("New dashboard password: ")
        if len(pw) < 6:
            print("Use at least 6 characters.")
            return 1
        vault.set(migrate.PASSWORD_KEY, auth.hash_password(pw))
        vault.set(SESSION_KEY, auth.new_session_key())  # signs everyone out
        print("Password changed.")
        return 0
    if cmd == "quarantine-count":
        print(len(db.quarantined()))
        return 0
    from .service import Service
    service = Service(db, vault)
    if cmd == "run-once":
        service.run_all(only=args.mailbox, force=True)
        for run in db.runs(len(db.mailboxes()) or 1):
            print(run)
        return 0
    if cmd == "test-model":
        ok = True
        for r in service.test_model():
            ok &= r["ok"]
            print(f"  {r['label']:16} -> {r['category'] or 'NO ANSWER':9} {r['seconds']:4.1f}s  "
                  f"{'ok' if r['ok'] else 'WRONG'}  ({r['reason']})")
        return 0 if ok else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
