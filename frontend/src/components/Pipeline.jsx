function steps(mode) {
  const f = mode === "freelancer";
  return [
    { key: "planning", agent: "Query Strategist", does: "Writes the search queries" },
    {
      key: "sourcing",
      agent: f ? "Opportunity Sourcer" : "Prospect Sourcer",
      does: f ? "Finds jobs, posts and clients" : "Finds matching profiles",
    },
    { key: "enriching", agent: "Contact Enricher", does: "Looks up email and phone" },
    { key: "qualifying", agent: "Lead Qualifier", does: "Scores fit" },
  ];
}

function detail(step, search) {
  const s = search.stats;
  if (step.key === "planning") return search.queries.length ? `${search.queries.length} queries` : "";
  if (step.key === "sourcing") return s.found ? `${s.found} results` : "";
  if (step.key === "enriching") return s.enriched ? `${s.with_email} emails · ${s.with_phone} phones` : "";
  return "";
}

export default function Pipeline({ search }) {
  const { status, stage } = search;
  const list = steps(search.params.mode);
  const order = list.map((s) => s.key);
  const idx = status === "done" ? order.length : Math.max(order.indexOf(stage), status === "queued" ? -1 : 0);

  return (
    <ol className="pipeline" aria-label="Agent progress">
      {list.map((step, i) => {
        const state =
          status === "failed" && i === Math.max(idx, 0) ? "failed" : i < idx ? "done" : i === idx ? "active" : "idle";
        return (
          <li key={step.key} className={`step ${state}`}>
            <span className="dot" aria-hidden="true" />
            <div>
              <div className="step-agent">{step.agent}</div>
              <div className="step-does">{detail(step, search) || step.does}</div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
