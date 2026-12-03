import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import SearchForm from "./components/SearchForm.jsx";
import Pipeline from "./components/Pipeline.jsx";
import LeadsTable from "./components/LeadsTable.jsx";
import History from "./components/History.jsx";
import Onboarding from "./components/Onboarding.jsx";
import Outreach from "./components/Outreach.jsx";
import DraftDialog from "./components/DraftDialog.jsx";

const RUNNING = new Set(["queued", "running"]);
const SOURCE_LABEL = { jobs: "Job listings", posts: "Hiring posts", people: "Potential clients" };
const DEFAULT_FILTERS = { query: "", kind: "all", contactOnly: false };

export default function App() {
  const [config, setConfig] = useState(null);
  const [profile, setProfile] = useState(null); // null = still loading
  const [history, setHistory] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [search, setSearch] = useState(null);
  const [filters, setFilters] = useState(DEFAULT_FILTERS);
  const [page, setPage] = useState(1);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [view, setView] = useState("leads"); // "leads" | "outreach"
  const [campaignId, setCampaignId] = useState(null);
  const [draftOpen, setDraftOpen] = useState(false);
  const [outreachTab, setOutreachTab] = useState(null);
  const [notice, setNotice] = useState("");
  const timer = useRef(null);

  const refreshHistory = useCallback(async () => {
    try {
      setHistory(await api.listSearches());
    } catch (e) {
      setError(e.message);
    }
  }, []);

  // Returning from Google's consent screen
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const g = q.get("gmail");
    if (!g) return;
    if (g === "connected") setNotice("Gmail connected.");
    else setError(`Gmail connection failed: ${q.get("reason") || "unknown reason"}`);
    setView("outreach");
    setOutreachTab("setup");
    window.history.replaceState({}, "", window.location.pathname);
  }, []);

  // Initial load
  useEffect(() => {
    api.config().then(setConfig).catch((e) => setError(e.message));
    api.getProfile().then((p) => setProfile(p || {})).catch((e) => {
      setProfile({});
      setError(e.message);
    });
    api
      .listSearches()
      .then((items) => {
        setHistory(items);
        if (items.length) setActiveId(items[0].id);
      })
      .catch((e) => setError(e.message));
  }, []);

  // Load + poll the active search while it runs
  useEffect(() => {
    clearTimeout(timer.current);
    if (!activeId) {
      setSearch(null);
      return;
    }
    let cancelled = false;
    const tick = async () => {
      try {
        const s = await api.getSearch(activeId, {
          page,
          page_size: 20,
          q: filters.query,
          kind: filters.kind,
          contact_only: filters.contactOnly,
        });
        if (cancelled) return;
        setSearch(s);
        if (RUNNING.has(s.status)) timer.current = setTimeout(tick, 2000);
        else refreshHistory();
      } catch (e) {
        if (!cancelled) setError(e.message);
      }
    };
    tick();
    return () => {
      cancelled = true;
      clearTimeout(timer.current);
    };
  }, [activeId, filters, page, refreshHistory]);

  const saveProfile = (next) => {
    setProfile(next);
    api.saveProfile(next).catch((e) => setError(e.message));
  };

  const chooseMode = (mode) => saveProfile({ ...profile, mode, forms: profile?.forms || {} });

  const start = async (params) => {
    setError("");
    setSubmitting(true);
    try {
      saveProfile({ ...profile, mode: params.mode, forms: { ...(profile.forms || {}), [params.mode]: params } });
      const { id } = await api.createSearch(params);
      setPage(1);
      setActiveId(id);
      await refreshHistory();
    } catch (e) {
      setError(e.message);
    } finally {
      setSubmitting(false);
    }
  };

  const makeCampaign = async (body) => {
    const { id } = await api.createCampaign(search.id, body);
    setDraftOpen(false);
    setCampaignId(id);
    setOutreachTab("review");
    setView("outreach");
  };

  const remove = async (id) => {
    try {
      await api.deleteSearch(id);
      if (id === activeId) setActiveId(null);
      refreshHistory();
    } catch (e) {
      setError(e.message);
    }
  };

  const running = !!search && RUNNING.has(search.status);
  const mode = profile?.mode;

  let disabledReason = "";
  if (config) {
    if (!config.llm) disabledReason = "Add GEMINI_API_KEY to the backend .env to run searches.";
    else if (!config.discovery) disabledReason = "Add SERPER_API_KEY to the backend .env to find results.";
  }
  const noEnrichment = config && !config.apollo && !config.hunter;
  const jobsNeedHunter = config && config.apollo && !config.hunter && mode === "freelancer";

  if (profile === null) return <div className="shell"><p className="sub">Loading…</p></div>;

  return (
    <div className="shell">
      <header className="top">
        <div>
          <h1>Prospector</h1>
          <p className="tagline">
            {mode === "freelancer"
              ? "Add your skills. The agents find work that needs them, and someone to contact."
              : "Tell the agents who buys what you sell. They find the people and their contact details."}
          </p>
        </div>
        {mode && (
          <nav className="mode-switch" aria-label="Section">
            <button type="button" className={view === "leads" ? "on" : ""} aria-pressed={view === "leads"}
                    onClick={() => setView("leads")}>Find leads</button>
            <button type="button" className={view === "outreach" ? "on" : ""} aria-pressed={view === "outreach"}
                    onClick={() => { setOutreachTab(null); setView("outreach"); }}>Outreach</button>
          </nav>
        )}
        {mode && view === "leads" && (
          <div className="mode-switch" role="group" aria-label="Mode">
            <button type="button" className={mode === "freelancer" ? "on" : ""} aria-pressed={mode === "freelancer"}
                    onClick={() => chooseMode("freelancer")}>Freelancer</button>
            <button type="button" className={mode === "business" ? "on" : ""} aria-pressed={mode === "business"}
                    onClick={() => chooseMode("business")}>Service or product</button>
          </div>
        )}
      </header>

      {error && (
        <div className="banner error" role="alert">
          <span>{error}</span>
          <button type="button" onClick={() => setError("")} aria-label="Dismiss">×</button>
        </div>
      )}
      {notice && (
        <div className="banner ok" role="status">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice("")} aria-label="Dismiss">×</button>
        </div>
      )}
      {noEnrichment && (
        <div className="banner">
          No contact provider is set up. Add APOLLO_API_KEY or HUNTER_API_KEY to the backend .env, or results will have no email or phone.
        </div>
      )}
      {jobsNeedHunter && (
        <div className="banner">
          Contacts for job listings come from Hunter. Add HUNTER_API_KEY to get them; hiring posts and people still work with Apollo.
        </div>
      )}

      {!mode ? (
        <Onboarding onChoose={chooseMode} />
      ) : view === "outreach" ? (
        <Outreach
          mode={mode}
          campaignId={campaignId}
          initialTab={outreachTab}
          onOpenCampaign={setCampaignId}
          onError={setError}
        />
      ) : (
        <main className="layout">
          <aside className="side">
            <SearchForm
              key={mode}
              mode={mode}
              initial={profile.forms?.[mode]}
              onSubmit={start}
              busy={submitting || running}
              disabledReason={disabledReason}
            />
            <History
              items={history}
              activeId={activeId}
              onSelect={(id) => {
                setPage(1);
                setActiveId(id);
              }}
              onDelete={remove}
            />
          </aside>

          <section className="main">
            {!search && (
              <div className="empty big">
                <h2>No search yet</h2>
                <p>
                  {mode === "freelancer"
                    ? "Add your skills on the left and choose Find work. A typical run takes a few minutes."
                    : "Add one or more target roles on the left and choose Find leads. A typical run takes a few minutes."}
                </p>
              </div>
            )}

            {search && (
              <>
                <div className="run-head">
                  <div>
                    <h2>
                      {(search.params.mode === "freelancer" && search.params.skills.length
                        ? search.params.skills
                        : search.params.roles
                      ).join(", ")}
                    </h2>
                    <p className="sub">
                      {[
                        ...(search.params.mode === "freelancer" ? search.params.sources.map((s) => SOURCE_LABEL[s]) : []),
                        ...search.params.locations,
                        ...search.params.industries,
                      ].join(" · ") || "Any location or industry"}
                    </p>
                  </div>
                  <div className="run-actions">
                    {search.status === "done" && search.stats.with_email > 0 && (
                      <button type="button" className="primary slim" onClick={() => setDraftOpen(true)}>Draft emails</button>
                    )}
                    <div className={`pill ${search.status}`}>{search.status}</div>
                  </div>
                </div>

                <Pipeline search={search} />

                {search.status === "failed" && (
                  <div className="banner error">
                    <span>The search stopped: {search.error || "unknown error"}. Check the backend logs and try again.</span>
                  </div>
                )}
                {search.status === "done" && search.summary && <p className="summary">{search.summary}</p>}

                <LeadsTable
                  leads={search.leads}
                  pagination={search.pagination}
                  page={page}
                  filters={filters}
                  onFiltersChange={(next) => {
                    setFilters(next);
                    setPage(1);
                  }}
                  onPageChange={setPage}
                  searchStatus={search.status}
                  contactFallback={search.params.require_contact && search.pagination.total > 0
                    && search.stats.with_email + search.stats.with_phone === 0}
                  onExport={() => api.downloadCsv(search.id).catch((e) => setError(e.message))}
                />

                <details className="logs">
                  <summary>Agent activity ({search.logs.length})</summary>
                  <ul>
                    {[...search.logs].reverse().map((l, i) => (
                      <li key={i}>
                        <span className="log-agent">{l.agent}</span> {l.message}
                      </li>
                    ))}
                  </ul>
                </details>
              </>
            )}
          </section>
        </main>
      )}

      {draftOpen && search && <DraftDialog search={search} onClose={() => setDraftOpen(false)} onCreate={makeCampaign} />}
    </div>
  );
}