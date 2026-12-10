"""Mailbox connectors."""
from __future__ import annotations

from ..config import Config, MailboxConfig
from ..vault import SecretStore, token_cache_key


def outlook_auth(mb: MailboxConfig, vault: SecretStore | None, token_path=None):
    """Hotmail sign-in whose token cache lives in the encrypted store (v2) or a file (v1)."""
    from .outlook import OutlookAuth
    if vault is None:
        return OutlookAuth(mb.client_id, token_path)
    key = token_cache_key(mb.name)
    return OutlookAuth(mb.client_id, load=lambda: vault.get(key), save=lambda blob: vault.set(key, blob))


def make_provider(cfg: Config, mb: MailboxConfig, vault: SecretStore | None = None):
    token = cfg.token_path(mb.name)
    if mb.kind == "gmail_imap":
        from .gmail_imap import GmailImapProvider
        return GmailImapProvider(mb.name, mb.username, mb.app_password, mb.quarantine_name)
    if mb.kind == "gmail":
        from .gmail import GmailProvider
        return GmailProvider(mb.name, token, mb.quarantine_name)
    if mb.kind == "outlook":
        from .outlook import OutlookProvider
        return OutlookProvider(mb.name, mb.client_id, token, mb.quarantine_name,
                               auth=outlook_auth(mb, vault, token))
    raise ValueError(f"Unknown mailbox kind {mb.kind!r} (use 'gmail_imap', 'gmail' or 'outlook')")


def test_gmail_imap(username: str, app_password: str, quarantine_name: str = "Quarantine") -> str:
    """Log in, find the special folders and make the Quarantine label. Returns the Trash folder name."""
    from .gmail_imap import GmailImapProvider
    p = GmailImapProvider("test", username, app_password, quarantine_name)
    folders = p.folders()
    p.quarantine_ids()
    return folders["trash"]
