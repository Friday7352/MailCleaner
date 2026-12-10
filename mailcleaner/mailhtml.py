"""Turn an email's HTML (or plain text) into a safe, self-contained document for a sandboxed iframe.

Defence in depth:
  1. this sanitizer drops scripts, frames, forms, meta refreshes, event handlers and javascript: links;
  2. the document carries a Content-Security-Policy that blocks all remote loads (remote images only
     when the person clicks "Load images");
  3. the dashboard shows it in <iframe sandbox="allow-popups allow-popups-to-escape-sandbox">, so even
     anything missed here can't run script or touch the dashboard.
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser

DROP_WITH_CONTENT = {"script", "noscript", "iframe", "frame", "frameset", "object", "embed", "applet", "template",
                     "head", "title"}
DROP_TAG_ONLY = {"meta", "link", "base", "form", "input", "button", "select", "option", "textarea", "html", "body",
                 "svg", "math", "portal"}
URL_ATTRS = {"href", "src", "action", "formaction", "xlink:href", "background", "poster", "cite", "srcset"}
BAD_SCHEME = re.compile(r"^\s*(javascript|vbscript|data:text/html|data:image/svg)", re.I)
VOID = {"area", "br", "col", "hr", "img", "source", "track", "wbr"}
REMOTE_IMG = re.compile(r"""(<img[^>]+src\s*=\s*["']?\s*(https?:)?//|url\(\s*['"]?\s*(https?:)?//|"""
                        r"""background\s*=\s*["']?\s*https?:)""", re.I)
URL_TEXT = re.compile(r"https?://[^\s<>\"']+")

BASE_CSS = ("html{background:#fff}body{margin:16px 20px;color:#1d1d1f;font:14px/1.5 -apple-system,"
            "'Segoe UI',system-ui,sans-serif;word-wrap:break-word;overflow-wrap:anywhere}"
            "img{max-width:100%;height:auto}pre{white-space:pre-wrap;font:inherit}a{color:#0a64d6}"
            "table{max-width:100%}")


class _Sanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0

    def _attrs(self, tag: str, attrs) -> str:
        parts = []
        for name, value in attrs:
            name = (name or "").lower()
            if not name or name.startswith("on") or name in ("srcdoc", "formaction", "http-equiv"):
                continue
            value = value or ""
            if name in URL_ATTRS and BAD_SCHEME.match(value):
                continue
            if name == "style" and re.search(r"expression\s*\(|javascript:|behavior\s*:", value, re.I):
                continue
            parts.append(f' {name}="{html.escape(value, quote=True)}"')
        if tag == "a":
            parts = [p for p in parts if not p.startswith(" rel=") and not p.startswith(" target=")]
            parts.append(' rel="noopener noreferrer" target="_blank"')
        return "".join(parts)

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in DROP_WITH_CONTENT:
            if tag not in VOID:
                self.skip += 1
            return
        if self.skip or tag in DROP_TAG_ONLY:
            return
        self.out.append(f"<{tag}{self._attrs(tag, attrs)}>")

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if self.skip or tag in DROP_WITH_CONTENT or tag in DROP_TAG_ONLY:
            return
        self.out.append(f"<{tag}{self._attrs(tag, attrs)}>")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in DROP_WITH_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag in DROP_TAG_ONLY or tag in VOID:
            return
        self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))

    def handle_comment(self, data):
        pass

    def handle_decl(self, decl):
        pass

    def handle_pi(self, data):
        pass


def sanitize(markup: str) -> str:
    p = _Sanitizer()
    try:
        p.feed(markup)
        p.close()
    except Exception:  # truly broken HTML: fall back to text
        return text_to_html(re.sub(r"<[^>]+>", " ", markup))
    return "".join(p.out)


def text_to_html(text: str) -> str:
    escaped = html.escape(text or "", quote=False)
    linked = URL_TEXT.sub(lambda m: f'<a href="{m.group(0)}" rel="noopener noreferrer" target="_blank">'
                                    f"{m.group(0)}</a>", escaped)
    return f"<pre>{linked}</pre>"


def csp(images: bool) -> str:
    img = "img-src data:" + (" https: http:" if images else "")
    return f"default-src 'none'; style-src 'unsafe-inline'; {img}; font-src data:"


def render(markup: str | None, text: str | None, images: bool = False) -> dict:
    """Returns {"srcdoc": full HTML document, "remote_images": bool}."""
    if markup and markup.strip():
        body, remote = sanitize(markup), bool(REMOTE_IMG.search(markup))
    else:
        body, remote = text_to_html(text or "(This email has no text.)"), False
    doc = (f'<!doctype html><html><head><meta charset="utf-8">'
           f'<meta http-equiv="Content-Security-Policy" content="{csp(images)}">'
           f'<base target="_blank"><style>{BASE_CSS}</style></head><body>{body}</body></html>')
    return {"srcdoc": doc, "remote_images": remote}
