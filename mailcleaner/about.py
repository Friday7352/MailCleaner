"""Version notes shown once after an update, and the QR code for opening the dashboard on a phone."""
from __future__ import annotations

# Newest first. Short, plain lines: this is what the "What's new" box shows after an update.
CHANGES: list[tuple[str, list[str]]] = [
    ("1.1.0", [
        "Updates from the app: Settings > Updates shows when a new version is out, and Update now installs it. You can also turn on automatic updates.",
        "Stays signed in on your phone, including the home-screen app, until you sign out.",
        "The installer checks your graphics card and free space, and recommends an AI model that fits.",
    ]),
    ("1.0.0", [
        "Home page: see at a glance if everything is working, today's numbers and a 14-day chart.",
        "Problems show at the top with a button to fix them, like a mailbox that needs to sign in again.",
        "Phone layout with tabs at the bottom. On iPhone: Share > Add to Home Screen to use it like an app.",
        "Foldables like iPhone Duo: phone layout when folded, list and email side by side when open, upright or sideways.",
        "Settings > Phone and other computers: scan a QR code to open Mail Cleaner on your phone.",
        "Backup & restore your filters, email types, allowlist and settings (passwords are never included).",
        "The installer has a checkbox to allow your phone and other computers on your network.",
        "The installer checks your graphics card and free space, and recommends an AI model that fits.",
    ]),
]


def notes_since(seen: str | None) -> list[dict]:
    """Every version newer than `seen` (all of them if unknown), newest first."""
    def key(v: str):
        return tuple(int(p) for p in v.split(".") if p.isdigit())
    if seen and key(seen) > key(CHANGES[0][0]):  # recorded by a pre-release build numbered higher than 1.0.0
        seen = None
        return [{"version": CHANGES[0][0], "items": CHANGES[0][1]}]
    return [{"version": v, "items": items} for v, items in CHANGES if not seen or key(v) > key(seen)]


def qr_svg(text: str) -> str | None:
    try:
        import segno
    except ImportError:  # optional: the page shows the address as text without it
        return None
    import io
    buf = io.BytesIO()  # a standalone SVG (with xmlns) so it can be used as an <img>
    segno.make(text, error="m").save(buf, kind="svg", scale=5, border=2, dark="#000", light="#fff", xmldecl=False)
    return buf.getvalue().decode("utf-8")
