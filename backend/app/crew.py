import json
import os

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

from crewai import LLM, Agent, Crew, Process, Task  # noqa: E402

from . import db  # noqa: E402
from .config import settings  # noqa: E402
from .schemas import SearchParams  # noqa: E402
from .tools import build_tools  # noqa: E402


def _llm() -> LLM:
    if settings.gemini_api_key:
        os.environ["GEMINI_API_KEY"] = settings.gemini_api_key
    return LLM(model=settings.llm_model, api_key=settings.gemini_api_key or None, temperature=0.2)


def run_crew(search_id: str, params: SearchParams, website_summary: str = "") -> str:
    """Run the four-agent pipeline for one search. Returns the final summary text."""
    llm = _llm()
    t = build_tools(search_id, params)
    freelancer = params.mode == "freelancer"

    brief_data = params.model_dump()
    if website_summary:
        brief_data["website_summary"] = website_summary
    brief = json.dumps(brief_data, indent=2)

    strategist = Agent(
        role="Query Strategist",
        goal=(
            "Turn a freelancer's skills into searches that surface job listings, hiring posts and likely clients on LinkedIn."
            if freelancer else
            "Turn a prospecting brief into searches that surface the right public LinkedIn profiles."
        ),
        backstory=(
            "You are a research specialist who is an expert at Google X-ray searches against "
            "linkedin.com. You know title and skill synonyms and how to vary queries so results do not overlap."
        ),
        tools=[t["save_search_queries"]],
        llm=llm, allow_delegation=False, max_iter=6, verbose=False,
    )
    sourcer = Agent(
        role="Opportunity Sourcer" if freelancer else "Prospect Sourcer",
        goal=(
            "Collect as many relevant job listings, hiring posts and prospective clients as the brief needs."
            if freelancer else
            "Collect as many on-target LinkedIn profiles as the brief needs."
        ),
        backstory="You run the planned searches and collect clean, de-duplicated result lists.",
        tools=[t["source_prospects"]],
        llm=llm, allow_delegation=False, max_iter=5, verbose=False,
    )
    enricher = Agent(
        role="Contact Enricher",
        goal=(
            "Find a named contact with a work email and phone for each opportunity, using licensed data only."
            if freelancer else
            "Find a verified work email and phone number for each prospect, using licensed data only."
        ),
        backstory=(
            "You look up contact details through data providers. You never guess or "
            "construct email addresses yourself."
        ),
        tools=[t["enrich_prospects"]],
        llm=llm, allow_delegation=False, max_iter=5, verbose=False,
    )
    qualifier = Agent(
        role="Lead Qualifier",
        goal=(
            "Score every opportunity for how well it fits the freelancer, using only the data provided."
            if freelancer else
            "Score every prospect for fit against what the user is selling, using only the data provided."
        ),
        backstory="You are a pragmatic sales-ops analyst. You never invent facts.",
        tools=[t["get_leads_to_score"], t["save_lead_scores"]],
        llm=llm, allow_delegation=False, max_iter=8, verbose=False,
    )

    if freelancer:
        plan_text = (
            f"Brief (the user is a freelancer looking for work):\n{brief}\n\n"
            "Write 8 to 12 Google X-ray queries across the requested `sources`:\n"
            "- jobs: LinkedIn job listings posted 1 to 14 days ago. Start with site:linkedin.com/jobs/view "
            "and add the skills or job titles plus freelance / contract / remote wording. Prefer listings showing they are still "
            "accepting applications or actively hiring; exclude wording that says applications are closed.\n"
            "- posts: potential clients announcing they need help. Start with site:linkedin.com/posts and combine "
            "phrases like \"looking for\", \"hiring\", \"need\" with the skills; exclude posts where the author is "
            "marketing their own freelance services.\n"
            "- people: decision makers explicitly looking to hire a freelancer or contractor (founders, CTOs, "
            "heads of product, hiring managers). Start with site:linkedin.com/in and add hiring-intent phrases, "
            "industries and locations. Exclude profiles that market themselves as freelancers.\n"
            "Rules: only use the requested sources, spread queries across them, quote each skill and group "
            "synonyms with OR, include locations (and \"remote\" if remote_only), never use the exclude "
            "keywords, keep each query under 250 characters.\n"
            "Then call save_search_queries ONCE with a JSON array of the queries."
        )
        source_text = (
            "Call source_prospects with pages_per_query=2 to collect job listings, posts and profiles. "
            "If fewer than half of the target number are found, call it once more with pages_per_query=3. "
            f"The target is about {min(params.max_leads * 3, 200)} results."
        )
        enrich_text = (
            "Call enrich_prospects once. It finds the person behind each post or profile, and a hiring "
            "contact at the company for each job listing."
        )
        qualify_text = (
            f"Brief:\n{brief}\n\n"
            "1. Call get_leads_to_score.\n"
            "2. Score each lead 0-100 for how well it fits this freelancer: skill match (highest weight), "
            "freelance/contract/remote suitability, location fit, and clarity of the opportunity "
            "(a named company and a specific role or request). Having contact info does not raise the score. "
            "Use only the data provided.\n"
            "3. Call save_lead_scores ONCE with a JSON array of {\"id\", \"score\", \"reason\"} covering every lead. "
            "Each reason is at most 20 words.\n"
            "4. Finish with a 2-3 sentence summary for the freelancer: what kinds of work were found and where to start."
        )
    else:
        plan_text = (
            f"Prospecting brief:\n{brief}\n\n"
            "If website_summary is present, use it to understand the offer and to pick better title synonyms and "
            "industry words.\n"
            "Write 6 to 10 Google X-ray queries. Rules:\n"
            "- Every query starts with: site:linkedin.com/in\n"
            "- Quote each title and group synonyms with OR, e.g. (\"CTO\" OR \"Chief Technology Officer\").\n"
            "- Add locations, industries, seniority words, target companies and keywords from the brief.\n"
            "- Vary the angle across queries: title only, title + location, title + industry, "
            "title + target company, title + keyword.\n"
            "- Do not use the exclude keywords. Keep each query under 250 characters.\n"
            "Then call save_search_queries ONCE with a JSON array of the queries."
        )
        source_text = (
            "Call source_prospects with pages_per_query=2 to collect profiles. "
            "If fewer than half of the target number of prospects are found, call it once more "
            f"with pages_per_query=3. The target is about {min(params.max_leads * 3, 200)} prospects."
        )
        enrich_text = "Call enrich_prospects once to look up emails and phone numbers for all prospects."
        qualify_text = (
            f"Prospecting brief:\n{brief}\n\n"
            "1. Call get_leads_to_score.\n"
            "2. Score each lead 0-100 for fit: role match (highest weight), seniority, industry, "
            "location, company relevance to the offering. Leads with contact info are not scored higher "
            "for that reason alone. Use only the data provided.\n"
            "3. Call save_lead_scores ONCE with a JSON array of {\"id\", \"score\", \"reason\"} covering every lead. "
            "Each reason is at most 20 words.\n"
            "4. Finish with a 2-3 sentence summary of the results for the user."
        )

    plan = Task(description=plan_text,
                expected_output="One sentence confirming how many queries were saved and the strategy used.",
                agent=strategist)
    source = Task(description=source_text,
                  expected_output="How many results were found, with two or three examples.",
                  agent=sourcer)
    enrich = Task(description=enrich_text,
                  expected_output="How many emails and phone numbers were found.",
                  agent=enricher)
    qualify = Task(description=qualify_text,
                   expected_output="A 2-3 sentence plain-language summary of the lead list.",
                   agent=qualifier)

    def on_task(output) -> None:
        agent = getattr(output, "agent", "") or "Agent"
        db.log(search_id, str(agent), "Finished its task")

    crew = Crew(
        agents=[strategist, sourcer, enricher, qualifier],
        tasks=[plan, source, enrich, qualify],
        process=Process.sequential,
        task_callback=on_task,
        verbose=False,
    )
    result = crew.kickoff()
    logs = db.get_logs(search_id)
    source_agent = "Opportunity Sourcer" if freelancer else "Prospect Sourcer"
    source_was_run = any(
        entry["agent"] == source_agent and entry["message"].startswith("Found ")
        for entry in logs
    )
    if not source_was_run:
        db.log(search_id, "System", "Sourcer skipped its tool; running the planned search directly")
        t["source_prospects"].func(pages_per_query=2)

    logs = db.get_logs(search_id)
    enrichment_was_run = any(
        entry["agent"] == "Contact Enricher" and entry["message"].startswith("Done:")
        for entry in logs
    )
    if not enrichment_was_run or not source_was_run:
        db.log(search_id, "System", "Ensuring contact enrichment ran for discovered results")
        t["enrich_prospects"].func()
    return (getattr(result, "raw", None) or str(result) or "").strip()
