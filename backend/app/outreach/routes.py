import html
import json
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field, field_validator

from ..auth import require_key
from ..config import settings
from . import campaigns, compose, countries, drafting, gmail, policy, store, unsub

router = APIRouter(dependencies=[Depends(require_key)])
public = APIRouter()


# ---------------------------------------------------------------- models
class SenderProfile(BaseModel):
    full_name: str = Field("", max_length=120)
    role: str = Field("", max_length=120)
    business_name: str = Field("", max_length=160)
    website: str = Field("", max_length=300)
    signature: str = Field("", max_length=600)
    postal_address: str = Field("", max_length=300)
    calendly_url: str = Field("", max_length=300)
    portfolio_links: list[str] = []
    proof_points: str = Field("", max_length=3000)
    rates: str = Field("", max_length=500)
    availability: str = Field("", max_length=300)

    @field_validator("portfolio_links")
    @classmethod
    def clean_links(cls, v: list[str]) -> list[str]:
        return [x.strip() for x in v if x and x.strip()][:10]

    @field_validator("calendly_url")
    @classmethod
    def calendly_ok(cls, v: str) -> str:
        v = v.strip()
        if v and not v.lower().startswith("https://"):
            raise ValueError("The Calendly link must start with https://")
        return v


class CampaignCreate(BaseModel):
    pitch: str = Field("", max_length=1500)
    angles: list[str] = []
    min_score: int = Field(0, ge=0, le=100)
    lead_ids: list[int] | None = None


class EmailPatch(BaseModel):
    subject: str | None = Field(None, max_length=200)
    body: str | None = Field(None, max_length=4000)


class Regenerate(BaseModel):
    extra_context: str | None = Field(None, max_length=4000)
    instruction: str = Field("", max_length=500)


class Ids(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)


class SuppressIn(BaseModel):
    email: str = Field(max_length=200)


# ---------------------------------------------------------------- overview / gmail
@router.get("/api/outreach/overview")
def overview():
    sender = store.get_sender()
    return {
        "gmail": gmail.status(),
        "today": policy.today_status(),
        "sender_missing": {
            "freelancer": drafting.missing_sender_fields(sender, "freelancer"),
            "business": drafting.missing_sender_fields(sender, "business"),
        },
    }


@router.get("/api/gmail/status")
def gmail_status():
    return gmail.status()


@router.get("/api/gmail/auth-url")
def gmail_auth_url():
    try:
        return {"url": gmail.auth_url()}
    except gmail.GmailError as e:
        raise HTTPException(400, str(e))


@router.post("/api/gmail/disconnect", status_code=204)
def gmail_disconnect():
    gmail.disconnect()


@public.get("/api/gmail/callback")
def gmail_callback(code: str = "", state: str = "", error: str = ""):
    base = settings.frontend_url.rstrip("/")
    if error or not code:
        return RedirectResponse(f"{base}/?gmail=error&reason={error or 'cancelled'}")
    try:
        gmail.handle_callback(code, state)
    except gmail.GmailError as e:
        from urllib.parse import quote
        return RedirectResponse(f"{base}/?gmail=error&reason={quote(str(e))}")
    return RedirectResponse(f"{base}/?gmail=connected")


# ---------------------------------------------------------------- sender + settings
@router.get("/api/sender")
def get_sender():
    return store.get_sender()


@router.put("/api/sender")
def put_sender(p: SenderProfile):
    store.save_sender(p.model_dump())
    return p.model_dump()


@router.get("/api/outreach/settings")
def get_settings():
    return policy.get_settings().model_dump()


@router.put("/api/outreach/settings")
def put_settings(s: policy.OutreachSettings):
    current = policy.get_settings()
    s.paused, s.paused_reason = current.paused, current.paused_reason  # pause state has its own endpoints
    policy.save_settings(s)
    return s.model_dump()


@router.post("/api/outreach/pause")
def pause():
    s = policy.get_settings()
    s.paused, s.paused_reason = True, "Paused by you"
    policy.save_settings(s)
    return policy.today_status()


@router.post("/api/outreach/resume")
def resume():
    s = policy.get_settings()
    s.paused, s.paused_reason = False, ""
    policy.save_settings(s)
    return policy.today_status()


@router.get("/api/outreach/countries")
def list_countries():
    return [{"iso": i, "name": n} for n, i in countries.COUNTRIES]


# ---------------------------------------------------------------- campaigns
def _campaign_view(c: dict[str, Any], with_emails: bool) -> dict[str, Any]:
    c = dict(c)
    c["counts"] = store.campaign_counts(c["id"])
    if with_emails:
        c["emails"] = store.list_emails(c["id"])
        c["footer"] = compose.footer_text(store.get_sender(), f"{settings.public_base_url.rstrip('/')}/u/<unique-link>")
        c["signature"] = compose.signature_text(store.get_sender())
    return c


@router.post("/api/searches/{search_id}/campaign", status_code=201)
def create_campaign(search_id: str, body: CampaignCreate):
    try:
        return campaigns.create_from_search(search_id, body.pitch, body.angles, body.min_score, body.lead_ids)
    except campaigns.CampaignError as e:
        raise HTTPException(400, str(e))


@router.get("/api/campaigns")
def list_campaigns():
    return store.list_campaigns()


@router.get("/api/campaigns/{cid}")
def get_campaign(cid: str):
    c = store.get_campaign(cid)
    if not c:
        raise HTTPException(404, "Campaign not found")
    return _campaign_view(c, True)


@router.delete("/api/campaigns/{cid}", status_code=204)
def delete_campaign(cid: str):
    if store.campaign_has_sent(cid):
        raise HTTPException(409, "This campaign has sent emails, so it is kept for your records")
    store.delete_campaign(cid)


# ---------------------------------------------------------------- emails
def _editable(e: dict | None) -> dict:
    if not e:
        raise HTTPException(404, "Email not found")
    return e


@router.patch("/api/emails/{eid}")
def patch_email(eid: int, p: EmailPatch):
    e = _editable(store.get_email(eid))
    if e["status"] not in ("draft", "approved", "rejected", "failed"):
        raise HTTPException(409, f"Can't edit an email that is {e['status']}")
    fields: dict[str, Any] = {}
    if p.subject is not None:
        if not p.subject.strip():
            raise HTTPException(422, "Subject can't be empty")
        fields["subject"] = p.subject.strip()
    if p.body is not None:
        if not p.body.strip():
            raise HTTPException(422, "Body can't be empty")
        fields["body"] = p.body.strip()
    if e["status"] == "approved" and fields:
        fields["status"] = "draft"  # edits need a fresh approval
    store.update_email(eid, **fields)
    return store.get_email(eid)


@router.post("/api/emails/approve")
def approve(body: Ids):
    approved, skipped = 0, 0
    now = store.now_iso()
    for eid in body.ids:
        e = store.get_email(eid)
        if not e or e["status"] != "draft":
            skipped += 1
            continue
        if store.is_suppressed(e["to_email"]):
            store.update_email(eid, status="skipped", note="On your suppression list")
            skipped += 1
            continue
        store.update_email(eid, status="approved", approved_at=now, send_after=now, note="")
        store.log_event(eid, "approved")
        approved += 1
    return {"approved": approved, "skipped": skipped}


@router.post("/api/emails/{eid}/reject")
def reject(eid: int):
    e = _editable(store.get_email(eid))
    if e["status"] not in ("draft", "approved"):
        raise HTTPException(409, f"Can't reject an email that is {e['status']}")
    store.update_email(eid, status="rejected")
    store.log_event(eid, "rejected")
    return store.get_email(eid)


@router.post("/api/emails/{eid}/regenerate")
def regenerate(eid: int, body: Regenerate = Body(default_factory=Regenerate)):
    e = _editable(store.get_email(eid))
    if e["status"] not in ("draft", "rejected", "failed"):
        raise HTTPException(409, f"Can't regenerate an email that is {e['status']}")
    fields: dict[str, Any] = {"status": "drafting", "note": ""}
    if body.extra_context is not None:
        fields["extra_context"] = body.extra_context.strip()
        fields["low_context"] = 0 if body.extra_context.strip() else e["low_context"]
    store.update_email(eid, **fields)
    store.set_campaign_status(e["campaign_id"], "drafting")
    drafting.submit(eid, body.instruction.strip())
    return store.get_email(eid)


@router.post("/api/emails/{eid}/test")
def test_send(eid: int):
    e = _editable(store.get_email(eid))
    if not e["subject"] or not e["body"]:
        raise HTTPException(409, "This email has no draft yet")
    if not gmail.connected():
        raise HTTPException(400, "Connect Gmail first")
    try:
        msg = compose.build_message(e, store.get_sender(), gmail.connected_email(),
                                    to_addr=gmail.connected_email(), subject_prefix="[TEST] ")
        gmail.send(msg)
    except gmail.GmailError as ex:
        raise HTTPException(502, str(ex))
    return {"sent_to": gmail.connected_email()}


# ---------------------------------------------------------------- suppression
@router.get("/api/suppression")
def get_suppression():
    return store.list_suppression()


@router.post("/api/suppression", status_code=201)
def add_suppression(body: SuppressIn):
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(422, "Enter a valid email address")
    store.suppress(email, "manual")
    store.cancel_unsent_for(email, "On your suppression list")
    return {"email": email}


@router.delete("/api/suppression/{email}", status_code=204)
def remove_suppression(email: str):
    if not store.remove_suppression(email):
        raise HTTPException(409, "Only addresses you added manually can be removed")


# ---------------------------------------------------------------- public unsubscribe pages
_PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Unsubscribe</title><style>body{{font:16px/1.5 system-ui,sans-serif;max-width:30rem;margin:12vh auto;padding:0 1.25rem;color:#101828}}
button{{font:inherit;padding:.6rem 1.1rem;border:0;border-radius:6px;background:#2547d0;color:#fff;cursor:pointer}}</style>{body}"""


@public.get("/u/{token}", response_class=HTMLResponse)
def unsubscribe_page(token: str):
    eid = unsub.verify(token)
    row = store.get_email(eid) if eid else None
    if not row:
        return HTMLResponse(_PAGE.format(body="<h1>Link not valid</h1><p>This unsubscribe link is invalid or expired.</p>"), status_code=404)
    who = html.escape(store.get_sender().get("full_name", "this sender"))
    body = (f"<h1>Unsubscribe</h1><p>Stop receiving emails from {who} at <b>{html.escape(row['to_email'])}</b>?</p>"
            f'<form method="post"><button type="submit">Confirm unsubscribe</button></form>')
    return HTMLResponse(_PAGE.format(body=body))


@public.post("/u/{token}", response_class=HTMLResponse)
def unsubscribe_do(token: str):
    eid = unsub.verify(token)
    addr = unsub.perform(eid) if eid else None
    if not addr:
        return HTMLResponse(_PAGE.format(body="<h1>Link not valid</h1><p>This unsubscribe link is invalid or expired.</p>"), status_code=404)
    return HTMLResponse(_PAGE.format(body=f"<h1>You're unsubscribed</h1><p>{html.escape(addr)} won't receive further emails from this sender.</p>"))