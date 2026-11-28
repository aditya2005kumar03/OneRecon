"""Email delivery (reports, critical-break alerts).

Uses SMTP when ``ONERECON_SMTP_HOST`` is configured; otherwise the message is
written as an ``.eml`` file to ``<data_dir>/outbox`` so nothing is lost and the
delivery is still auditable.
"""
from __future__ import annotations

import logging
import mimetypes
import re
import smtplib
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

from app.config import get_settings

log = logging.getLogger(__name__)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def parse_recipients(value: str | list | None) -> list[str]:
    if not value:
        return []
    items = value if isinstance(value, list) else re.split(r"[;,\s]+", value)
    out = [i.strip() for i in items if i and i.strip()]
    bad = [i for i in out if not _EMAIL.match(i)]
    if bad:
        raise ValueError(f"Invalid email address(es): {', '.join(bad)}")
    return out


def send_email(to: list[str], subject: str, body: str, attachments: list[str] | None = None,
               html: str | None = None) -> tuple[str, str]:
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.smtp_from
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
    for a in attachments or []:
        p = Path(a)
        if not p.exists():
            continue
        ctype, _ = mimetypes.guess_type(p.name)
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)
    failure = ""
    if s.smtp_host:
        try:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
                if s.smtp_starttls:
                    smtp.starttls()
                if s.smtp_user:
                    smtp.login(s.smtp_user, s.smtp_password)
                smtp.send_message(msg)
            return "sent", f"via {s.smtp_host}:{s.smtp_port} to {', '.join(to)}"
        except Exception as exc:
            log.error("SMTP delivery failed: %s", exc)
            failure = f"SMTP failed ({exc.__class__.__name__}); "
    fname = s.outbox_dir / f"{datetime.utcnow():%Y%m%dT%H%M%S%f}_{re.sub(r'[^A-Za-z0-9]+', '_', subject)[:60]}.eml"
    fname.write_bytes(bytes(msg))
    reason = failure or "SMTP not configured - "
    return "queued", f"{reason}saved to outbox/{fname.name}"
