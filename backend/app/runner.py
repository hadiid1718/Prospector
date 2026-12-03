import logging
import re
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore

from . import db
from .schemas import SearchParams
from .web import fetch_site_summary

log = logging.getLogger("prospector")

# One worker: this is a single-user tool and provider quotas are shared.
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="crew")
MAX_OUTSTANDING_SEARCHES = 4
_slots = BoundedSemaphore(MAX_OUTSTANDING_SEARCHES)


def submit(search_id: str) -> bool:
    if not _slots.acquire(blocking=False):
        return False
    try:
        future = _executor.submit(_run, search_id)
    except Exception:
        _slots.release()
        raise
    future.add_done_callback(lambda _: _slots.release())
    return True


def _heuristic_score(lead: dict, params: SearchParams) -> int:
    """Fallback score when the Lead Qualifier did not score a lead."""
    text = " ".join([lead["title"], lead["opening"], lead["snippet"], lead["company"]]).lower()
    loc_text = f"{lead['location']} {lead['snippet']}".lower()
    score = 25
    if params.mode == "freelancer":
        skills = params.skills or params.roles
        hits = sum(1 for s in skills if s.lower() in text)
        score += min(hits * 15, 45)
        if re.search(r"freelanc|contract|remote|part[- ]time", text):
            score += 15
    else:
        for role in params.roles:
            words = [w for w in re.split(r"\W+", role.lower()) if len(w) > 2]
            if words and all(w in text for w in words):
                score += 40
                break
        if any(s.lower() in text for s in params.seniority):
            score += 10
        if any(i.lower() in text for i in params.industries):
            score += 10
    if any(l.lower() in loc_text for l in params.locations):
        score += 10
    return min(score, 95)


def _finalize(search_id: str, params: SearchParams) -> None:
    leads = db.get_leads(search_id, only_kept=False)
    for l in leads:
        if l["score"] is None:
            s = _heuristic_score(l, params)
            db.update_lead(l["id"], score=s, fit_reason="Scored by keyword match")
            l["score"] = s
    pool = [l for l in leads if (l["email"] or l["phone"])] if params.require_contact else leads
    if params.require_contact and leads and not pool:
        db.log(
            search_id,
            "System",
            "No contacts were found; keeping discovered results so the completed search is not empty",
        )
        pool = leads
    pool.sort(key=lambda l: (-(l["score"] or 0), l["id"]))
    db.set_kept(search_id, [l["id"] for l in pool[: params.max_leads]])


def _run(search_id: str) -> None:
    try:
        row = db.get_search_row(search_id)
        if not row:
            return
        params = SearchParams(**row["params"])
        db.update_search(search_id, status="running", stage="planning")
        db.log(search_id, "System", "Search started")

        site = ""
        if params.mode == "business" and params.website_url:
            site = fetch_site_summary(params.website_url)
            db.log(search_id, "System", "Read your website" if site else "Couldn't read your website; continuing without it")

        from .crew import run_crew  # imported lazily so the API boots fast

        summary = run_crew(search_id, params, website_summary=site)
        _finalize(search_id, params)

        s = db.stats(search_id)
        if not summary:
            summary = f"Found {s['found']} leads, {s['with_email']} with an email."
        db.update_search(search_id, status="done", stage="done", summary=summary[:1200])
        db.log(search_id, "System", f"Finished: {s['found']} leads, {s['with_email']} emails, {s['with_phone']} phones")
    except Exception as e:  # noqa: BLE001
        log.exception("Search %s failed", search_id)
        db.update_search(search_id, status="failed", stage="failed", error=str(e)[:500])
        db.log(search_id, "System", f"Failed: {e}")
