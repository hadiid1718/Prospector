"""Builds the final plain-text message: body + signature + compliance footer + headers."""
import re
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Any

from . import unsub


def _clean_header(v: str) -> str:
    return re.sub(r"[\r\n]+", " ", v or "").strip()


def footer_text(sender: dict[str, Any], unsub_url: str) -> str:
    biz = sender.get("business_name") or sender.get("full_name", "")
    return "\n".join(
        [
            f"{biz}, {sender.get('postal_address', '')}",
            "I found your work details through public sources, including LinkedIn.",
            f"Don't want to hear from me? Unsubscribe: {unsub_url}",
        ]
    )


def signature_text(sender: dict[str, Any]) -> str:
    sig = (sender.get("signature") or "").strip()
    if sig:
        return sig
    lines = [sender.get("full_name", "")]
    if sender.get("role"):
        lines.append(sender["role"])
    if sender.get("website"):
        lines.append(sender["website"])
    return "\n".join(x for x in lines if x)


def full_text(body: str, sender: dict[str, Any], unsub_url: str) -> str:
    return f"{body.strip()}\n\n{signature_text(sender)}\n\n--\n{footer_text(sender, unsub_url)}\n"


def build_message(
    row: dict[str, Any],
    sender: dict[str, Any],
    from_addr: str,
    *,
    to_addr: str | None = None,
    subject_prefix: str = "",
) -> EmailMessage:
    url = unsub.url_for(row["id"])
    msg = EmailMessage()
    msg["From"] = formataddr((_clean_header(sender.get("full_name", "")), from_addr))
    msg["To"] = formataddr((_clean_header(row.get("to_name", "")), to_addr or row["to_email"]))
    msg["Subject"] = _clean_header(subject_prefix + row["subject"])
    msg["Message-ID"] = make_msgid(domain=from_addr.rsplit("@", 1)[-1])
    msg["List-Unsubscribe"] = f"<{url}>, <mailto:{from_addr}?subject=unsubscribe>"
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(full_text(row["body"], sender, url))
    return msg