# Prospector

A four-agent CrewAI crew that finds work or clients on LinkedIn and pulls contact details into a React dashboard. Built for one end user per install.

On first launch you choose who you are. The choice and your last inputs are remembered, and you can switch any time.

## Two modes

**Freelancer.** Add your skills (and optionally the job titles you offer, locations, remote-only). Pick where to look:
- **Job listings**: LinkedIn jobs matching your skills and dated 1–14 days ago. Listings without a usable date are excluded. Each gets a hiring contact at the company (name, title, email, phone).
- **Hiring posts**: people posting that they need help. The contact is the post's author.
- **Potential clients**: founders, CTOs, product heads and hiring managers who might need your skills.

**Service or product.** Describe what you sell, add your website (the agents read it to understand the offer), and add the roles that buy it, plus locations and industries. Results are those people with their email and phone.

## The agents

| Agent | Job | Tool |
|---|---|---|
| Query Strategist | Turns the brief into 6-12 Google X-ray queries for profiles, jobs or posts | `save_search_queries` |
| Prospect / Opportunity Sourcer | Runs the queries and collects results (Serper) | `source_prospects` |
| Contact Enricher | Hunter email finder by LinkedIn profile URL; Hunter company search for job listings | `enrich_prospects` |
| Lead Qualifier | Scores each result 0-100 with a short reason | `get_leads_to_score`, `save_lead_scores` |

Results live in SQLite, not in the LLM context, so agents pass tiny arguments and runs stay cheap. If an agent skips a step, the backend falls back (default queries, keyword scoring), so a run always finishes. Job listings at the same company share one contact lookup.

**Why not scrape LinkedIn directly?** Logging in or scraping breaks LinkedIn's Terms and gets accounts banned. This uses Google results for public URLs plus Hunter for contact lookups. Job freshness is based on the date Google reports for each result; emails are never guessed.

## Setup

### Backend (Python 3.10 - 3.13)
```bash
cd backend
python -m venv .venv
# macOS/Linux
source .venv/bin/activate
# Windows PowerShell
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
# macOS/Linux
cp .env.example .env
# Windows PowerShell
Copy-Item .env.example .env
uvicorn app.main:app --reload --port 8000
```

Keys:
- `GEMINI_API_KEY` (required). Change `LLM_MODEL` for another model (any LiteLLM string).
- `SERPER_API_KEY` (required, finds profiles, jobs and posts). https://serper.dev
- `HUNTER_API_KEY` for people and company contact lookups. Profiles and post authors use their LinkedIn profile URLs; job listings use a company search.

### Frontend
```bash
cd frontend
npm install
npm run dev     # http://localhost:5173, proxies /api to :8000
```

## API

- `GET/PUT /api/profile` remembered mode and last-used inputs
- `POST /api/searches` start a search (`mode`: `freelancer` | `business`)
- `GET /api/searches` history
- `GET /api/searches/{id}` status, stats, a page of results, and agent log (the UI polls this every 2s)
- `GET /api/searches/{id}/export.csv`
- `DELETE /api/searches/{id}`

The search detail endpoint accepts `page` (1-based, default `1`), `page_size` (default `20`, maximum `100`), `q` (case-insensitive text search), `kind` (`all`, `job`, `post`, or `person`), and `contact_only` (`true` to require an email or phone). Its response includes a `pagination` object with the current page, page size, total matching results, and page count.

Set `APP_API_KEY` (backend) and `VITE_API_KEY` (frontend) if you expose this beyond localhost. Existing databases upgrade automatically.

## Notes

- Job-listing titles from Google vary, so company and role parsing is best-effort. When it can't find a company, that listing is kept but gets no contact.
- A job's contact is someone at the company (recruiter, founder, head of), not necessarily who posted it.
- Hunter only returns contact details available for the supplied person/company and your API plan. A phone number may not be available even when an email is found.
- Job application status and applicant counts are shown when Google search results expose them. Explicitly closed listings are skipped; LinkedIn is not scraped directly, so unreported status/counts remain unconfirmed.
- Each search spends provider credits. `Only return results with an email or phone` stops lookups once enough contacts are found.
- One search runs at a time, with up to three queued; additional requests are rejected until capacity is available. This keeps provider rate limits safe and bounds queued work.
- Cold outreach is subject to GDPR, CAN-SPAM and similar rules in your market.
