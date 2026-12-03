"""Turn a finished search into a campaign of draft emails (one per unique contact)."""
import uuid
from collections import defaultdict
from typing import Any

from .. import db
from ..schemas import SearchParams
from . import countries, drafting, policy, store


class CampaignError(Exception):
    pass


def create_from_search(search_id: str, pitch: str, angles: list[str], min_score: int,
                       lead_ids: list[int] | None) -> dict[str, Any]:
    row = db.get_search_row(search_id)
    if not row:
        raise CampaignError("Search not found")
    if row["status"] != "done":
        raise CampaignError("Wait for the search to finish first")
    params = SearchParams(**row["params"])
    sender = store.get_sender()
    missing = drafting.missing_sender_fields(sender, params.mode)
    if missing:
        raise CampaignError("Complete your sender profile first: " + ", ".join(missing))

    if params.mode == "freelancer":
        angles = ["proposal"]
    else:
        angles = [a for a in angles if a in drafting.BUSINESS_ANGLES] or ["problem_insight_offer"]

    leads = [l for l in db.get_leads(search_id) if l["email"]]
    if lead_ids is not None:
        wanted = set(lead_ids)
        leads = [l for l in leads if l["id"] in wanted]
    leads = [l for l in leads if (l["score"] or 0) >= min_score]
    if not leads:
        raise CampaignError("No leads with an email match those filters")

    # One email per contact. Several jobs at one company share a contact, so pick the best-scoring lead.
    groups: dict[str, list[dict]] = defaultdict(list)
    for l in leads:
        groups[l["email"].lower()].append(l)

    cid = uuid.uuid4().hex[:10]
    name = ", ".join((params.skills or params.roles)[:3]) or "Campaign"
    store.create_campaign(cid, search_id, name, params.mode, pitch.strip(), angles)
    settings = policy.get_settings()

    n = 0
    for addr, group in groups.items():
        group.sort(key=lambda l: (-(l["score"] or 0), l["id"]))
        best = group[0]
        flag, iso = countries.flag_for(best["location"], addr, settings.blocked_countries)
        base = dict(campaign_id=cid, lead_id=best["id"], to_email=addr, to_name=best["full_name"] or "",
                    to_country=iso, country_flag=flag, step=0, angle=angles[n % len(angles)])
        skip = None
        if store.is_suppressed(addr):
            skip = "On your suppression list"
        elif store.already_handled(addr):
            skip = "Already contacted or queued in another campaign"
        elif flag == "blocked":
            skip = f"Blocked country: {countries.ISO_NAME.get(iso, iso)}"
        if skip:
            store.insert_email(**base, status="skipped", note=skip)
            continue
        others = [l["opening"] for l in group[1:] if l["opening"]]
        low = best["kind"] in ("job", "post") and len(best["snippet"] or "") < 80
        store.insert_email(
            **base, status="drafting", low_context=1 if low else 0,
            context_auto=("Other openings at this company: " + "; ".join(others[:4])) if others else "",
        )
        n += 1

    counts = store.campaign_counts(cid)
    if not counts.get("drafting"):
        store.set_campaign_status(cid, "ready")
    for e in store.list_emails(cid):
        if e["status"] == "drafting":
            drafting.submit(e["id"])
    return {"id": cid, "counts": counts}