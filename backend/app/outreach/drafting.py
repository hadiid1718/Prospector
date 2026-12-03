"""Copywriter + Reviewer agents that write the first email for each lead."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from pydantic import BaseModel, Field

from .. import db
from ..schemas import SearchParams
from . import store

ANGLES: dict[str, str] = {
    "proposal": (
        "Write a concise proposal for this specific opportunity: show you understood the need, state the "
        "relevant experience from the sender facts, and propose a clear first step."
    ),
    "problem_insight_offer": (
        "Name one specific problem this role or company likely has, give one genuine insight into why it "
        "persists, then offer how the sender solves it."
    ),
    "proof_led": (
        "Lead with the single most relevant proof point from the sender facts, then connect it to the "
        "recipient's situation."
    ),
    "question_led": (
        "Open with one sharp, specific question about the recipient's situation, then briefly say how the "
        "sender helps."
    ),
}
BUSINESS_ANGLES = [a for a in ANGLES if a != "proposal"]

# Drafting is slow and rate-limited; two at a time is plenty.
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="draft")


class DraftOut(BaseModel):
    subject: str
    body: str
    issues: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- sender facts
def missing_sender_fields(sender: dict[str, Any], mode: str) -> list[str]:
    missing = []
    if not (sender.get("full_name") or "").strip():
        missing.append("Your name")
    if not (sender.get("postal_address") or "").strip():
        missing.append("Postal address (required in every email)")
    has_proof = len((sender.get("proof_points") or "").strip()) >= 20 or bool(sender.get("portfolio_links"))
    if not has_proof:
        missing.append("Proof points or portfolio links")
    if mode == "business" and not (sender.get("business_name") or "").strip():
        missing.append("Business name")
    return missing


def _sender_facts(sender: dict[str, Any]) -> str:
    lines = [f"- Name: {sender.get('full_name', '')}"]
    for key, label in (
        ("role", "Role"), ("business_name", "Business"), ("website", "Website"),
        ("proof_points", "Proof points"), ("rates", "Rates"), ("availability", "Availability"),
    ):
        if (sender.get(key) or "").strip():
            lines.append(f"- {label}: {sender[key].strip()}")
    if sender.get("portfolio_links"):
        lines.append("- Portfolio links (do not put links in the email, mention work by name only): "
                     + ", ".join(sender["portfolio_links"]))
    return "\n".join(lines)


def _recipient_block(lead: dict[str, Any], email: dict[str, Any]) -> str:
    kind = lead["kind"]
    lines = [f"- Recipient first name: {(email['to_name'] or '').split(' ')[0] or '(unknown)'}"]
    if kind == "job":
        lines += [f"- Source: a job listing for \"{lead['opening']}\" at {lead['company']}",
                  f"- Recipient: {email['to_name'] or 'a hiring contact'}"
                  + (f", {lead['title']}" if lead["title"] else "") + f" at {lead['company']}"]
    elif kind == "post":
        lines += [f"- Source: a LinkedIn post by the recipient: \"{lead['opening']}\"",
                  f"- Recipient company: {lead['company'] or '(unknown)'}"]
    else:
        lines += [f"- Recipient: {email['to_name']}, {lead['title'] or 'role unknown'} at {lead['company'] or 'unknown company'}"]
    if lead.get("location"):
        lines.append(f"- Location: {lead['location']}")
    if lead.get("snippet"):
        lines.append(f"- Search snippet: {lead['snippet'][:300]}")
    if email.get("context_auto"):
        lines.append(f"- Also noticed: {email['context_auto']}")
    if email.get("extra_context"):
        lines.append(f"- Extra context from the sender (trust this): {email['extra_context'][:2500]}")
    return "\n".join(lines)


def build_prompts(email: dict[str, Any], lead: dict[str, Any], campaign: dict[str, Any],
                  params: SearchParams, sender: dict[str, Any], instruction: str = "") -> tuple[str, str]:
    freelancer = params.mode == "freelancer"
    angle = ANGLES.get(email["angle"], ANGLES["proposal" if freelancer else "problem_insight_offer"])
    if freelancer:
        pitch = (
            "The sender is a freelancer looking for paid work. Skills: " + ", ".join(params.skills or params.roles)
            + (f". About them: {params.offering}" if params.offering else "")
            + (f". Pitch notes: {campaign['pitch']}" if campaign["pitch"] else "")
        )
        if lead["kind"] == "person":
            pitch += ". There is no specific opening; introduce a relevant capability for this person's company."
    else:
        pitch = (
            f"The sender sells: {params.offering or '(see sender facts)'}"
            + (f". Website: {params.website_url}" if params.website_url else "")
            + (f". Pitch angle from the sender: {campaign['pitch']}" if campaign["pitch"] else "")
        )

    write = f"""Write the FIRST cold email from the sender to the recipient.

SENDER FACTS (the only facts you may use about the sender):
{_sender_facts(sender)}

RECIPIENT CONTEXT:
{_recipient_block(lead, email)}

WHAT TO PITCH:
{pitch}

ANGLE: {angle}
{('SENDER INSTRUCTION FOR THIS REWRITE: ' + instruction) if instruction else ''}

RULES:
- Body 80-130 words, plain text only. No HTML, markdown, bullets or emojis.
- Subject 3-7 words, specific, no clickbait, no ALL CAPS, no "Re:" or "Fwd:".
- Greeting: "Hi <first name>," or "Hello," if the first name is unknown.
- Open with something specific about the recipient or the opening. No flattery.
- Use only the sender facts and recipient context above. Never invent clients, numbers, results, tools, or years of experience. If a fact is missing, leave it out.
- Exactly one soft call to action (a reply or a short call). No links and no calendar link.
- No placeholders in brackets. No signature, address or sign-off name (added automatically).
Return the subject and the body."""

    review = """Review and fix the draft from the previous task. Check:
1. Every claim about the sender is supported by the sender facts; every claim about the recipient is supported by the recipient context. Remove or rewrite anything else.
2. Body is 80-130 words, plain text, with one soft call to action and no links.
3. No spam-trigger wording (free, guarantee, act now, limited time, 100%, $$$, urgent).
4. No placeholders in brackets, no signature block, correct greeting.
5. Tone is professional, human and specific, not salesy.
Fix problems directly. Return the FINAL subject and body, plus "issues": short notes (under 15 words each) on anything you changed that the sender should double-check, or facts that were missing. Use an empty list if there is nothing to flag."""
    return write, review


# ---------------------------------------------------------------- generation
def _generate(write_prompt: str, review_prompt: str, mode: str) -> DraftOut:
    """Run the two-agent crew. Isolated so tests can replace it."""
    from crewai import Agent, Crew, Process, Task

    from ..crew import _llm

    llm = _llm()
    writer = Agent(
        role="Copywriter",
        goal="Write a specific, credible, short cold email that earns a reply.",
        backstory=(
            "You are a senior freelance proposal writer." if mode == "freelancer"
            else "You are a B2B outbound marketer who writes professional, value-led emails."
        ) + " You never invent facts.",
        llm=llm, allow_delegation=False, max_iter=3, verbose=False,
    )
    reviewer = Agent(
        role="Compliance and Quality Reviewer",
        goal="Make sure the email is truthful, concise and safe to send.",
        backstory="You are a strict editor who removes unsupported claims and spammy wording.",
        llm=llm, allow_delegation=False, max_iter=3, verbose=False,
    )
    t1 = Task(description=write_prompt, expected_output="A subject line and an email body.", agent=writer)
    t2 = Task(description=review_prompt, expected_output="The final subject, body and issues.",
              agent=reviewer, context=[t1], output_pydantic=DraftOut)
    result = Crew(agents=[writer, reviewer], tasks=[t1, t2], process=Process.sequential, verbose=False).kickoff()
    parsed = getattr(result, "pydantic", None)
    if isinstance(parsed, DraftOut):
        return parsed
    raw = (getattr(result, "raw", "") or str(result)).strip()
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.M).strip()
    return DraftOut(**json.loads(raw))


def _post_check(d: DraftOut) -> DraftOut:
    issues = list(d.issues)
    body = d.body.strip()
    words = len(body.split())
    if words > 170:
        issues.append(f"Long ({words} words). Consider trimming.")
    if words < 40:
        issues.append(f"Very short ({words} words).")
    if re.search(r"https?://|www\.", body, re.I):
        issues.append("Contains a link. First emails land better without one.")
    if re.search(r"\[[^\]]{1,40}\]|\{\{.*?\}\}", body):
        issues.append("Contains a placeholder. Fix before sending.")
    return DraftOut(subject=d.subject.strip().strip('"')[:120], body=body, issues=issues[:6])


def run_draft(email_id: int, instruction: str = "") -> None:
    email = store.get_email(email_id)
    if not email:
        return
    try:
        lead = store.get_lead(email["lead_id"])
        campaign = store.get_campaign(email["campaign_id"])
        row = db.get_search_row(campaign["search_id"]) if campaign else None
        if not (lead and campaign and row):
            raise RuntimeError("The lead or campaign no longer exists")
        params = SearchParams(**row["params"])
        sender = store.get_sender()
        write, review = build_prompts(email, lead, campaign, params, sender, instruction)
        draft = _post_check(_generate(write, review, params.mode))
        if not draft.subject or not draft.body:
            raise RuntimeError("The model returned an empty draft")
        store.update_email(email_id, subject=draft.subject, body=draft.body,
                           issues=json.dumps(draft.issues), status="draft", note="")
        store.log_event(email_id, "drafted")
    except Exception as e:  # noqa: BLE001
        store.update_email(email_id, status="failed", note=f"Drafting failed: {str(e)[:250]}")
    finally:
        if email and store.drafting_remaining(email["campaign_id"]) == 0:
            store.set_campaign_status(email["campaign_id"], "ready")


def submit(email_id: int, instruction: str = "") -> None:
    _executor.submit(run_draft, email_id, instruction)