"""External data providers.

Design note: this app never logs into or scrapes LinkedIn directly (that violates
LinkedIn's Terms and gets accounts banned). Instead it
  1. discovers public LinkedIn URLs (profiles, job listings, posts) through Google
     results (Serper), and
  2. enriches them with contact data from Hunter.
"""
import re
import time
from typing import Any

import httpx

from .config import settings

TIMEOUT = httpx.Timeout(25.0)

_HOST = r"https?://(?:[a-z]{2,3}\.)?linkedin\.com"
_PERSON_RE = re.compile(_HOST + r"/in/([^/?#]+)", re.I)
_JOB_RE = re.compile(_HOST + r"/jobs/view/([^/?#]+)", re.I)
_POST_RE = re.compile(_HOST + r"/posts/([^/?#]+)", re.I)
_CLOSED_JOB_RE = re.compile(
    r"\b(?:no longer accepting applications|not accepting applications|"
    r"applications? (?:are )?closed|job posting closed|job is closed|"
    r"job (?:has )?expired|job is no longer available|position filled|"
    r"position no longer available)\b",
    re.I,
)
_OPEN_JOB_RE = re.compile(
    r"\b(?:accepting applications|actively hiring|apply now|easy apply)\b",
    re.I,
)


# ---------------------------------------------------------------- helpers
def _post(url: str, *, headers: dict, json: dict, retries: int = 2) -> httpx.Response:
    last: httpx.Response | None = None
    for attempt in range(retries + 1):
        r = httpx.post(url, headers=headers, json=json, timeout=TIMEOUT)
        if r.status_code != 429:
            return r
        last = r
        time.sleep(1.5 * (attempt + 1))
    return last  # type: ignore[return-value]


def _get(url: str, *, params: dict, retries: int = 2) -> httpx.Response:
    last: httpx.Response | None = None
    for attempt in range(retries + 1):
        r = httpx.get(url, params=params, timeout=TIMEOUT)
        if r.status_code != 429:
            return r
        last = r
        time.sleep(1.5 * (attempt + 1))
    return last  # type: ignore[return-value]


def split_name(full_name: str) -> tuple[str, str]:
    parts = [p for p in re.split(r"\s+", full_name.strip()) if p]
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], parts[-1]


def has_discovery() -> bool:
    return bool(settings.serper_api_key)


def has_enrichment() -> bool:
    return bool(settings.hunter_api_key)


# ---------------------------------------------------------------- discovery
def classify_url(url: str) -> tuple[str, str] | None:
    """Return (kind, canonical_url) for a LinkedIn profile, job listing or post."""
    url = url or ""
    m = _PERSON_RE.search(url)
    if m:
        return "person", f"https://www.linkedin.com/in/{m.group(1).lower()}"
    m = _JOB_RE.search(url)
    if m:
        return "job", f"https://www.linkedin.com/jobs/view/{m.group(1)}"
    m = _POST_RE.search(url)
    if m:
        return "post", f"https://www.linkedin.com/posts/{m.group(1)}"
    return None


def _strip_li(raw: str) -> str:
    return re.sub(r"\s*[\|\-–]\s*LinkedIn\s*$", "", raw or "", flags=re.I).strip()


def _parse_person(raw: str) -> tuple[str, str, str]:
    parts = [p.strip() for p in re.split(r"\s+[-–|]\s+", _strip_li(raw)) if p.strip()]
    name = parts[0].split(",")[0].strip() if parts else ""
    title = parts[1] if len(parts) > 1 else ""
    company = parts[2] if len(parts) > 2 else ""
    if not company and " at " in title:
        title, company = [s.strip() for s in title.rsplit(" at ", 1)]
    return name, title, company


def _parse_location(snippet: str) -> str:
    m = re.search(r"Location:\s*([^·\n\.]{2,80})", snippet or "", re.I)
    return m.group(1).strip() if m else ""


def _parse_job(raw: str, snippet: str, url: str) -> tuple[str, str, str]:
    """Return (role, company, location) from a job listing search result."""
    t = _strip_li(raw)
    role = company = loc = ""
    m = re.match(r"^(?P<c>.+?)\s+(?:is\s+)?hiring\s+(?P<r>.+?)(?:\s+in\s+(?P<l>.+))?$", t, re.I)
    if m:
        company, role, loc = m.group("c"), m.group("r"), m.group("l") or ""
    else:
        parts = [p.strip() for p in re.split(r"\s+[-–]\s+", t) if p.strip()]
        role = parts[0] if parts else ""
        company = parts[1] if len(parts) > 1 else ""
        loc = parts[2] if len(parts) > 2 else ""
    if not company or not role:
        slug = url.rsplit("/", 1)[-1]
        sm = re.match(r"^(?P<r>.+)-at-(?P<c>.+?)-\d+$", slug)
        if sm:
            role = role or sm.group("r").replace("-", " ").title()
            company = company or sm.group("c").replace("-", " ").title()
    return role.strip(), company.strip(), (loc or _parse_location(snippet)).strip()


def _job_application_status(text: str) -> str:
    if _CLOSED_JOB_RE.search(text):
        return "closed"
    if _OPEN_JOB_RE.search(text):
        return "open"
    return "unknown"


def _parse_applicant_count(text: str) -> str:
    over = re.search(r"\b(?:over|more than)\s+([\d,]+)\s+applicants?\b", text, re.I)
    if over:
        return f"{over.group(1)}+"
    ranged = re.search(r"\b([\d,]+)\s*[-–]\s*([\d,]+)\s+applicants?\b", text, re.I)
    if ranged:
        return f"{ranged.group(1)}-{ranged.group(2)}"
    count = re.search(r"\b([\d,]+)(\+)?\s+applicants?\b", text, re.I)
    if count:
        value = count.group(1)
        return f"{value}+" if count.group(2) else value
    return ""


def _parse_post(raw: str, snippet: str, url: str) -> tuple[str, str, str]:
    """Return (author_name, text, author_profile_url) from a post search result."""
    t = (raw or "").strip()
    name, text = "", ""
    m = re.match(r"^(?P<n>.+?)\s+on LinkedIn:\s*(?P<t>.*)$", t, re.I | re.S)
    if m:
        name, text = m.group("n").strip(), m.group("t").strip()
    username = url.rsplit("/", 1)[-1].split("_", 1)[0]
    author_url = f"https://www.linkedin.com/in/{username.lower()}" if username else ""
    return name or username, (text or snippet or "").strip(), author_url


def serper_search(query: str, page: int = 1, num: int = 10) -> list[dict[str, Any]]:
    """Run one Google query via Serper; return parsed LinkedIn candidates of any kind."""
    if not settings.serper_api_key:
        raise RuntimeError("SERPER_API_KEY is not set")
    r = _post(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": settings.serper_api_key, "Content-Type": "application/json"},
        json={"q": query, "num": num, "page": page},
    )
    r.raise_for_status()
    out: list[dict[str, Any]] = []
    for item in r.json().get("organic", []):
        cls = classify_url(item.get("link", ""))
        if not cls:
            continue
        kind, url = cls
        raw_title = item.get("title", "") or ""
        snippet = item.get("snippet", "") or ""
        lead: dict[str, Any] = {
            "kind": kind, "linkedin_url": url, "full_name": "", "title": "",
            "company": "", "location": "", "snippet": snippet, "opening": "", "author_url": "",
        }
        if kind == "person":
            name, title, company = _parse_person(raw_title)
            if not name:
                continue
            lead.update(full_name=name, title=title, company=company, location=_parse_location(snippet))
        elif kind == "job":
            job_text = f"{raw_title}\n{snippet}"
            application_status = _job_application_status(job_text)
            if application_status == "closed":
                continue
            role, company, loc = _parse_job(raw_title, snippet, url)
            if not role and not company:
                continue
            lead.update(
                opening=role,
                company=company,
                location=loc,
                application_status=application_status,
                applicant_count=_parse_applicant_count(job_text),
            )
        else:
            name, text, author_url = _parse_post(raw_title, snippet, url)
            if not text:
                continue
            lead.update(full_name=name, opening=text[:300], author_url=author_url)
        out.append(lead)
    return out


# ---------------------------------------------------------------- enrichment
def _clean_email(email: str | None) -> str:
    e = (email or "").strip().lower()
    if not e or "email_not_unlocked" in e or "@" not in e:
        return ""
    return e


def hunter_find(
    full_name: str = "",
    domain: str = "",
    company: str = "",
    linkedin_url: str = "",
) -> dict[str, Any]:
    params: dict[str, Any] = {"api_key": settings.hunter_api_key}
    first, last = split_name(full_name) if full_name else ("", "")
    if linkedin_url:
        params["linkedin_handle"] = linkedin_url
    if first and last:
        params["first_name"] = first
        params["last_name"] = last
    if not linkedin_url and not (first and last and (domain or company)):
        return {}
    if domain:
        params["domain"] = domain
    elif company:
        params["company"] = company
    r = _get("https://api.hunter.io/v2/email-finder", params=params)
    if r.status_code in (401, 403):
        raise RuntimeError(f"Hunter rejected the API key or plan ({r.status_code})")
    if r.status_code >= 400:
        return {}
    data = (r.json() or {}).get("data") or {}
    email = _clean_email(data.get("email"))
    phone = data.get("phone_number") or ""
    if not (email or phone):
        return {}
    status = ((data.get("verification") or {}).get("status")) or ""
    return {
        "email": email,
        "email_status": status or f"score {data.get('score', '?')}",
        "phone": phone,
        "contact_source": "hunter",
    }


# Titles most likely to own a hire, best first.
_CONTACT_PREF = (
    "recruit", "talent", "hiring", "human resources", "hr ", "people",
    "founder", "owner", "ceo", "chief", "cto", "head", "director", "vp",
    "vice president", "manager", "lead",
)


def hunter_company_contact(company: str) -> dict[str, Any]:
    """For a job listing: find the most relevant named person with an email at the hiring company."""
    if not company:
        return {}
    r = _get(
        "https://api.hunter.io/v2/domain-search",
        params={"company": company, "type": "personal", "limit": 10, "api_key": settings.hunter_api_key},
    )
    if r.status_code in (401, 403):
        raise RuntimeError(f"Hunter rejected the API key or plan ({r.status_code})")
    if r.status_code >= 400:
        return {}
    data = (r.json() or {}).get("data") or {}
    emails = [e for e in (data.get("emails") or []) if _clean_email(e.get("value"))]
    if not emails:
        return {}

    def rank(e: dict) -> tuple[int, int]:
        pos = (e.get("position") or "").lower()
        idx = next((i for i, k in enumerate(_CONTACT_PREF) if k in pos), len(_CONTACT_PREF))
        return idx, -(e.get("confidence") or 0)

    best = sorted(emails, key=rank)[0]
    name = " ".join(x for x in (best.get("first_name"), best.get("last_name")) if x)
    status = ((best.get("verification") or {}).get("status")) or f"confidence {best.get('confidence', '?')}"
    out = {
        "full_name": name,
        "title": best.get("position") or "",
        "email": _clean_email(best.get("value")),
        "email_status": status,
        "phone": best.get("phone_number") or "",
        "company_domain": data.get("domain") or "",
        "contact_source": "hunter",
    }
    li = classify_url(best.get("linkedin") or "") if "linkedin.com" in (best.get("linkedin") or "") else None
    if li and li[0] == "person":
        out["author_url"] = li[1]
    return out
