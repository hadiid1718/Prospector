"""CrewAI tools. Each tool is bound to one search job (closure over search_id).

Heavy data (profiles, jobs, contacts) lives in SQLite, not in the LLM context. Tools
take tiny arguments and return short summaries, so agents stay cheap and reliable.
All tool arguments are primitives (str/int/bool) because Gemini's function-calling
schema validator rejects loosely-typed lists/objects.
"""
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import zip_longest

from crewai.tools import tool

from . import db, providers
from .config import settings
from .schemas import SearchParams

MAX_QUERIES = 12
CLIENT_TITLES = ["Founder", "CEO", "CTO", "Head of Product", "Hiring Manager"]
_FREELANCER_TITLE_RE = re.compile(
    r"\b(?:freelancers?|freelance(?:\s+(?:developer|designer|consultant|writer|engineer))?|"
    r"self[- ]employed|independent contractor)\b",
    re.I,
)
_HIRING_INTENT_RE = re.compile(
    r"\b(?:looking to hire|looking for|seeking|hiring|need (?:a|an|to hire)|"
    r"want to hire|recruiting)\b",
    re.I,
)
_FREELANCE_SERVICE_RE = re.compile(
    r"\b(?:freelancers?|freelance|freelancing|contractors?|contract work|independent consultant)\b",
    re.I,
)
_SELF_PROMOTION_RE = re.compile(
    r"\b(?:i am|i'm|we are|we're)\s+(?:an? )?(?:freelancer|freelance "
    r"(?:developer|designer|consultant|writer|engineer))\b",
    re.I,
)


def _or_group(items: list[str], n: int = 4) -> str:
    return "(" + " OR ".join(f'"{i}"' for i in items[:n]) + ")" if items else ""


def fallback_queries(p: SearchParams) -> list[str]:
    """Deterministic queries used if the Query Strategist produced nothing."""
    locs = p.locations or [""]
    per_source: list[list[str]] = []

    def loc_part(loc: str) -> str:
        return f'"{loc}"' if loc else ""

    if p.mode == "freelancer":
        skills = _or_group(p.skills or p.roles, 5)
        titles = _or_group(p.roles) if p.roles else skills
        intent = "(freelance OR contract OR remote)" if not p.remote_only else "(freelance OR contract) remote"
        extra = " ".join(f'"{k}"' for k in p.keywords[:2])
        if "jobs" in p.sources:
            per_source.append(
                [
                    f'site:linkedin.com/jobs/view {titles} {intent} '
                    f'("actively hiring" OR "accepting applications" OR "Easy Apply" OR applicants) '
                    f'-"no longer accepting applications" {loc_part(l)} {extra}'.strip()
                    for l in locs[:3]
                ]
                + [
                    f'site:linkedin.com/jobs/view {skills} {intent} '
                    f'("actively hiring" OR "accepting applications" OR "Easy Apply" OR applicants) '
                    f'-"no longer accepting applications" {extra}'.strip()
                ]
            )
        if "posts" in p.sources:
            per_source.append(
                [f'site:linkedin.com/posts ("looking for" OR "hiring" OR "need") {skills} '
                 f'(freelancer OR freelance OR contractor) {loc_part(l)}'.strip() for l in locs[:3]]
            )
        if "people" in p.sources:
            inds = p.industries or [""]
            per_source.append(
                [
                    f'site:linkedin.com/in {_or_group(CLIENT_TITLES, 5)} '
                    f'("looking to hire" OR "looking for a freelancer" OR "hiring freelance" '
                    f'OR "need a contractor") "{i}" {loc_part(l)}'.replace('""', "").strip()
                 for l in locs[:2] for i in inds[:2]]
            )
    else:
        roles = _or_group(p.roles)
        inds = p.industries or [""]
        qs = []
        for loc in locs[:3]:
            for ind in inds[:3]:
                parts = ["site:linkedin.com/in", roles]
                if loc:
                    parts.append(f'"{loc}"')
                if ind:
                    parts.append(f'"{ind}"')
                qs.append(" ".join(parts))
        qs += [f'site:linkedin.com/in {roles} "{c}"' for c in p.target_companies[:4]]
        qs += [f'site:linkedin.com/in {roles} "{k}"' for k in p.keywords[:3]]
        per_source.append(qs)

    merged: list[str] = []
    for group in zip_longest(*per_source):
        for q in group:
            if q and q not in merged:
                merged.append(re.sub(r"\s+", " ", q))
    return merged[:MAX_QUERIES]


def _parse_json(text: str):
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    return json.loads(text)


def _describe(lead: dict) -> str:
    if lead["kind"] == "job":
        applicants = f", {lead['applicant_count']} applicants" if lead.get("applicant_count") else ""
        return f"Job: {lead['opening']} @ {lead['company']}{applicants}"
    if lead["kind"] == "post":
        return f"Post by {lead['full_name']}: {lead['opening'][:60]}"
    return f"{lead['full_name']} - {lead['title']} @ {lead['company']}"


def _is_self_promoting_freelancer(lead: dict) -> bool:
    text = " ".join((lead.get(key, "") or "") for key in ("title", "snippet"))
    return bool(_FREELANCER_TITLE_RE.search(text) or _SELF_PROMOTION_RE.search(text))


def _is_client_seeking_freelancer(lead: dict) -> bool:
    text = " ".join(
        (lead.get(key, "") or "")
        for key in ("title", "company", "opening", "snippet")
    )
    return bool(
        _HIRING_INTENT_RE.search(text)
        and _FREELANCE_SERVICE_RE.search(text)
        and not _SELF_PROMOTION_RE.search(text)
    )


def _is_self_promoting_post(lead: dict) -> bool:
    text = " ".join((lead.get(key, "") or "") for key in ("opening", "snippet"))
    return bool(_SELF_PROMOTION_RE.search(text) and not _HIRING_INTENT_RE.search(text))


def build_tools(search_id: str, params: SearchParams) -> dict:
    sid = search_id
    target = min(params.max_leads * (3 if params.require_contact else 2), 200)

    # ------------------------------------------------------------ planning
    @tool("save_search_queries")
    def save_search_queries(queries_json: str) -> str:
        """Save the final Google X-ray search queries used to find LinkedIn profiles,
        job listings and posts. Input: a JSON array of query strings. Each query should
        start with site:linkedin.com/in, site:linkedin.com/jobs/view or site:linkedin.com/posts.
        Call this exactly once with 6 to 12 queries."""
        db.set_stage(sid, "planning")
        try:
            raw = _parse_json(queries_json)
            if not isinstance(raw, list):
                raise ValueError("not a list")
        except Exception:
            return "Invalid input. Provide a JSON array of query strings."
        default_site = "site:linkedin.com/jobs/view" if params.sources == ["jobs"] else (
            "site:linkedin.com/posts" if params.sources == ["posts"] else "site:linkedin.com/in")
        cleaned: list[str] = []
        for q in raw:
            q = str(q).strip()
            if not q:
                continue
            if "linkedin.com/" not in q:
                q = f"{default_site} {q}"
            if q not in cleaned:
                cleaned.append(q[:300])
        cleaned = cleaned[:MAX_QUERIES]
        if not cleaned:
            return "No usable queries. Provide at least one."
        db.update_search(sid, queries=json.dumps(cleaned))
        db.log(sid, "Query Strategist", f"Planned {len(cleaned)} search queries")
        return f"Saved {len(cleaned)} queries."

    # ------------------------------------------------------------ sourcing
    @tool("source_prospects")
    def source_prospects(pages_per_query: int = 1) -> str:
        """Run the saved search queries and collect matching LinkedIn results
        (profiles, job listings, hiring posts). Takes pages_per_query between 1 and 3.
        Returns how many new results were found."""
        db.set_stage(sid, "sourcing")
        source_agent = "Opportunity Sourcer" if params.mode == "freelancer" else "Prospect Sourcer"
        if not providers.has_discovery():
            db.log(sid, source_agent, "SERPER_API_KEY missing - cannot search")
            return "ERROR: no discovery provider configured (SERPER_API_KEY)."

        row = db.get_search_row(sid) or {}
        queries = row.get("queries") or fallback_queries(params)
        if not row.get("queries"):
            db.update_search(sid, queries=json.dumps(queries))
            db.log(sid, source_agent, "No saved plan; using fallback queries")

        pages = max(1, min(int(pages_per_query or 1), 3))
        known = db.known_urls(sid) if params.skip_previously_found else set()
        excl = [e.lower() for e in params.exclude_keywords]
        allowed = set(params.sources)
        kind_map = {"jobs": "job", "posts": "post", "people": "person"}
        allowed_kinds = {kind_map[s] for s in allowed}

        jobs = [(q, p) for q in queries for p in range(1, pages + 1)]
        added, skipped, errors = 0, 0, 0
        lock = threading.Lock()
        previews: list[str] = []

        with ThreadPoolExecutor(max_workers=4) as ex:
            futures = {ex.submit(providers.serper_search, q, p): (q, p) for q, p in jobs}
            for fut in as_completed(futures):
                if added >= target:
                    for pending in futures:
                        pending.cancel()
                    break
                try:
                    results = fut.result()
                except Exception as e:  # noqa: BLE001
                    errors += 1
                    db.log(sid, source_agent, f"Search call failed: {e}")
                    continue
                for lead in results:
                    with lock:
                        if added >= target:
                            break
                        if lead["kind"] not in allowed_kinds or lead["linkedin_url"] in known:
                            skipped += 1
                            continue
                        if params.mode == "freelancer" and lead["kind"] == "person":
                            if _is_self_promoting_freelancer(lead) or not _is_client_seeking_freelancer(lead):
                                skipped += 1
                                continue
                        if params.mode == "freelancer" and lead["kind"] == "post":
                            if _is_self_promoting_post(lead):
                                skipped += 1
                                continue
                        blob = " ".join(
                            [lead["title"], lead["company"], lead["opening"], lead["snippet"]]
                        ).lower()
                        if any(x in blob for x in excl):
                            skipped += 1
                            continue
                        if db.insert_lead(sid, lead):
                            added += 1
                            known.add(lead["linkedin_url"])
                            if len(previews) < 5:
                                previews.append(_describe(lead))
                        else:
                            known.add(lead["linkedin_url"])
                            skipped += 1
        db.log(sid, source_agent, f"Found {added} new results ({skipped} skipped, {errors} failed calls)")
        return json.dumps({"new_results": added, "skipped": skipped, "failed_calls": errors, "examples": previews})

    # ------------------------------------------------------------ enrichment
    @tool("enrich_prospects")
    def enrich_prospects(only_missing: bool = True) -> str:
        """Look up email addresses and phone numbers for every result found so far:
        the person for profiles and posts, and a hiring contact at the company for job
        listings, using Hunter. Call this once. Returns counts of contacts found."""
        db.set_stage(sid, "enriching")
        if not providers.has_enrichment():
            for lead in db.get_leads(sid, only_kept=False):
                db.update_lead(lead["id"], enriched=1)
            db.log(
                sid,
                "Contact Enricher",
                "Done: HUNTER_API_KEY is not configured; contact lookups were unavailable",
            )
            return "ERROR: no contact provider configured (HUNTER_API_KEY). Contact details unavailable."

        leads = [l for l in db.get_leads(sid) if not l["enriched"]]
        job_leads = [l for l in leads if l["kind"] == "job"]
        other_leads = [l for l in leads if l["kind"] != "job"]

        state = {"contacts": 0, "done": 0}
        lock = threading.Lock()
        fatal: list[str] = []

        def enough() -> bool:
            return bool(fatal) or (params.require_contact and state["contacts"] >= params.max_leads)

        def record(lead_ids: list[int], data: dict) -> None:
            updates = {k: v for k, v in data.items() if v}
            updates["enriched"] = 1
            has_contact = bool(updates.get("email") or updates.get("phone"))
            for lid in lead_ids:
                db.update_lead(lid, **updates)
            with lock:
                state["done"] += len(lead_ids)
                if has_contact:
                    state["contacts"] += len(lead_ids)
                if state["done"] % 5 == 0:
                    db.log(sid, "Contact Enricher",
                           f"Checked {state['done']}/{len(leads)} results, {state['contacts']} with contact info")

        def work_profile(lead: dict) -> None:
            with lock:
                if enough():
                    return
            data: dict = {}
            try:
                linkedin_url = (
                    lead["author_url"] if lead["kind"] == "post" else lead["linkedin_url"]
                )
                data = providers.hunter_find(
                    lead["full_name"],
                    domain=lead["company_domain"],
                    company=lead["company"],
                    linkedin_url=linkedin_url,
                )
            except RuntimeError as e:
                with lock:
                    fatal.append(str(e))
                db.log(sid, "Contact Enricher", str(e))
                return
            except Exception as e:  # noqa: BLE001
                db.log(sid, "Contact Enricher", f"Lookup failed for {lead['full_name'] or lead['linkedin_url']}: {e}")
                return
            if lead["kind"] == "post":
                data.pop("full_name", None)  # keep the author's name from the post
            record([lead["id"]], data)

        # One lookup per company, shared by every job listing at that company.
        by_company: dict[str, list[dict]] = {}
        for l in job_leads:
            if l["company"]:
                by_company.setdefault(l["company"].lower(), []).append(l)
        for l in job_leads:
            if not l["company"]:
                db.update_lead(l["id"], enriched=1)

        def work_company(group: list[dict]) -> None:
            with lock:
                if enough():
                    return
            if not settings.hunter_api_key:
                return
            try:
                data = providers.hunter_company_contact(group[0]["company"])
            except RuntimeError as e:
                with lock:
                    fatal.append(str(e))
                db.log(sid, "Contact Enricher", str(e))
                return
            except Exception as e:  # noqa: BLE001
                db.log(sid, "Contact Enricher", f"Company lookup failed for {group[0]['company']}: {e}")
                return
            record([g["id"] for g in group], data)

        workers = max(1, settings.enrich_workers)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(work_profile, other_leads))
            list(ex.map(work_company, by_company.values()))

        s = db.stats(sid)
        db.log(sid, "Contact Enricher", f"Done: {s['with_email']} emails, {s['with_phone']} phones")
        return json.dumps({"checked": state["done"], "emails": s["with_email"], "phones": s["with_phone"], "errors": fatal})

    # ------------------------------------------------------------ qualification
    @tool("get_leads_to_score")
    def get_leads_to_score(limit: int = 50) -> str:
        """Return the results to be scored as compact JSON, each with an id, kind
        (person, job or post), opening, name, title, company, location, snippet and
        whether contact info exists."""
        db.set_stage(sid, "qualifying")
        leads = db.get_leads(sid)
        leads.sort(key=lambda l: (not (l["email"] or l["phone"]), l["id"]))
        limit = max(1, min(int(limit or 50), 60))
        compact = [
            {
                "id": l["id"],
                "kind": l["kind"],
                "opening": (l["opening"] or "")[:180],
                "name": l["full_name"],
                "title": l["title"],
                "company": l["company"],
                "location": l["location"],
                "snippet": (l["snippet"] or "")[:140],
                "application_status": l["application_status"],
                "applicant_count": l["applicant_count"],
                "has_contact": bool(l["email"] or l["phone"]),
            }
            for l in leads[:limit]
        ]
        return json.dumps(compact)

    @tool("save_lead_scores")
    def save_lead_scores(scores_json: str) -> str:
        """Save fit scores. Input: a JSON array like
        [{"id": 12, "score": 85, "reason": "React role at a Dubai SaaS company, remote OK"}].
        score is 0-100. reason is at most 20 words. Call once with every lead."""
        try:
            items = _parse_json(scores_json)
            if not isinstance(items, list):
                raise ValueError
        except Exception:
            return "Invalid input. Provide a JSON array of {id, score, reason}."
        valid = {l["id"] for l in db.get_leads(sid)}
        saved = 0
        for it in items:
            try:
                lid = int(it["id"])
                if lid not in valid:
                    continue
                score = max(0, min(100, int(float(it["score"]))))
                db.update_lead(lid, score=score, fit_reason=str(it.get("reason", ""))[:240])
                saved += 1
            except (KeyError, ValueError, TypeError):
                continue
        db.log(sid, "Lead Qualifier", f"Scored {saved} leads")
        return f"Saved {saved} scores."

    return {
        "save_search_queries": save_search_queries,
        "source_prospects": source_prospects,
        "enrich_prospects": enrich_prospects,
        "get_leads_to_score": get_leads_to_score,
        "save_lead_scores": save_lead_scores,
    }
