import { useEffect, useState } from "react";

const KIND_LABEL = { job: "Job listing", post: "Hiring post", person: "Person" };
const DEFAULT_FILTERS = { query: "", kind: "all", contactOnly: false };

function CopyButton({ text, label }) {
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
    } catch {
      /* clipboard blocked */
    }
  };

  return (
    <button type="button" className="mini" onClick={copy} aria-label={label}>
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

function CopyEmails({ emails }) {
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(emails.join(", "));
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    } catch {
      /* clipboard blocked */
    }
  };

  return (
    <button type="button" className="secondary" onClick={copy}>
      {copied ? "Copied" : "Copy page emails"}
    </button>
  );
}

function Score({ value }) {
  if (value == null) return <span className="muted">Not scored</span>;
  const tone = value >= 75 ? "hi" : value >= 50 ? "mid" : "lo";
  return (
    <span className={`score ${tone}`}>
      <span className="bar"><i style={{ width: `${value}%` }} /></span>
      {value}
    </span>
  );
}

function Lead({ lead }) {
  if (lead.kind === "job") {
    return (
      <>
        <a href={lead.linkedin_url} target="_blank" rel="noreferrer noopener" className="name">
          {lead.opening || "Job listing"}
        </a>
        <div className="sub">
          {lead.location || "Location not shown"}
          <span className={`application-state ${lead.application_status === "open" ? "open" : ""}`}>
            {lead.application_status === "open" ? "Accepting applications" : "Status not shown"}
          </span>
        </div>
      </>
    );
  }
  if (lead.kind === "post") {
    return (
      <>
        <a href={lead.linkedin_url} target="_blank" rel="noreferrer noopener" className="name">
          {lead.full_name || "LinkedIn post"}
        </a>
        <div className="sub">Hiring post</div>
        {lead.opening && <div className="excerpt">{lead.opening}</div>}
      </>
    );
  }
  return (
    <>
      <a href={lead.linkedin_url} target="_blank" rel="noreferrer noopener" className="name">
        {lead.full_name || "LinkedIn profile"}
      </a>
      <div className="sub">{lead.title || "Title not shown"}</div>
      {lead.location && <div className="sub">{lead.location}</div>}
    </>
  );
}

function Contact({ lead, searchStatus }) {
  const missing = lead.enriched
    ? "Not found"
    : searchStatus === "failed"
      ? "Lookup not completed"
      : "Lookup error";

  return (
    <div className="contact-stack">
      <div className="contact-value">
        {lead.email ? (
          <>
            <a href={`mailto:${lead.email}`}>{lead.email}</a>
            <CopyButton text={lead.email} label={`Copy email ${lead.email}`} />
          </>
        ) : (
          <span className="contact-missing">{missing} · email</span>
        )}
      </div>
      {lead.email_status && <span className={`status ${lead.email_status}`}>{lead.email_status}</span>}
      <div className="contact-value">
        {lead.phone ? (
          <>
            <a href={`tel:${lead.phone}`}>{lead.phone}</a>
            <CopyButton text={lead.phone} label={`Copy phone ${lead.phone}`} />
          </>
        ) : (
          <span className="contact-missing">{missing} · phone</span>
        )}
      </div>
      {lead.kind === "job" && lead.full_name && (
        <span className="sub">{lead.full_name}{lead.title ? ` · ${lead.title}` : ""}</span>
      )}
    </div>
  );
}

export default function LeadsTable({
  leads = [],
  pagination,
  page,
  filters = DEFAULT_FILTERS,
  onFiltersChange,
  onPageChange,
  searchStatus,
  contactFallback,
  onExport,
}) {
  const [queryDraft, setQueryDraft] = useState(filters.query);
  const emails = [...new Set(leads.map((lead) => lead.email).filter(Boolean))];
  const pageSize = pagination?.page_size || 20;
  const total = pagination?.total || 0;
  const pages = pagination?.pages || 1;
  const first = total ? (page - 1) * pageSize + 1 : 0;
  const last = Math.min(page * pageSize, total);

  useEffect(() => setQueryDraft(filters.query), [filters.query]);

  useEffect(() => {
    if (queryDraft === filters.query) return undefined;
    const timer = setTimeout(
      () => onFiltersChange({ ...filters, query: queryDraft }),
      250,
    );
    return () => clearTimeout(timer);
  }, [queryDraft, filters, onFiltersChange]);

  const setFilter = (key, value) => onFiltersChange({ ...filters, [key]: value });

  return (
    <section className="leads">
      <div className="results-heading">
        <div>
          <h2>Search results</h2>
          <p className="sub">
            {total ? `Showing ${first}–${last} of ${total}` : "No results match these filters"}
            {searchStatus === "failed" && " · partial results"}
          </p>
        </div>
        <div className="results-actions">
          {emails.length > 0 && <CopyEmails emails={emails} />}
          <button type="button" className="secondary" onClick={onExport}>Download CSV</button>
        </div>
      </div>

      {contactFallback && (
        <p className="results-note">
          No email or phone was found. Showing the discovered leads instead of an empty result list.
        </p>
      )}

      <div className="toolbar">
        <input
          type="search"
          value={queryDraft}
          onChange={(event) => setQueryDraft(event.target.value)}
          placeholder="Search all results by name, company, role…"
          aria-label="Search all results"
        />
        <select
          value={filters.kind}
          onChange={(event) => setFilter("kind", event.target.value)}
          aria-label="Result type"
        >
          <option value="all">All types</option>
          {Object.entries(KIND_LABEL).map(([value, label]) => (
            <option key={value} value={value}>{label}</option>
          ))}
        </select>
        <label className="check">
          <input
            type="checkbox"
            checked={filters.contactOnly}
            onChange={(event) => setFilter("contactOnly", event.target.checked)}
          />
          <span>Has contact info</span>
        </label>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Opportunity or person</th>
              <th>Company</th>
              <th>Applicants</th>
              <th>Contact details</th>
              <th>Fit</th>
            </tr>
          </thead>
          <tbody>
            {leads.length ? leads.map((lead) => (
                <tr key={lead.id}>
                  <td><Lead lead={lead} /></td>
                  <td>
                    {lead.company || <span className="muted">Not shown</span>}
                    {lead.company_domain && <div className="sub">{lead.company_domain}</div>}
                  </td>
                  <td>
                    {lead.kind !== "job" ? <span className="muted">—</span> : (
                      <span className="applicant-count">
                        {lead.applicant_count ? `${lead.applicant_count} applicants` : "Not shown"}
                      </span>
                    )}
                  </td>
                  <td><Contact lead={lead} searchStatus={searchStatus} /></td>
                  <td>
                    <details className="score-details">
                      <summary aria-label="Show why this score"><Score value={lead.score} /></summary>
                      <div className="score-reason">
                        <strong>Why this score:</strong> {lead.fit_reason || "No reason recorded."}
                        {lead.snippet && <p className="sub">Search result: {lead.snippet}</p>}
                        {lead.kind === "job" && (
                          <p className="sub">The contact is someone at the company, not necessarily the job poster.</p>
                        )}
                        {lead.contact_source && <p className="sub">Contact data from {lead.contact_source}.</p>}
                      </div>
                    </details>
                  </td>
                </tr>
            )) : (
              <tr>
                <td colSpan={5} className="table-empty">
                  {total ? "No results on this page." : "No leads were found. Try broader search terms or review the agent activity."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <nav className="pagination" aria-label="Search result pages">
        <span>{total ? `Page ${page} of ${pages}` : "Page 1"}</span>
        <div>
          <button type="button" className="secondary" disabled={page <= 1} onClick={() => onPageChange(page - 1)}>
            Previous
          </button>
          <button type="button" className="secondary" disabled={page >= pages} onClick={() => onPageChange(page + 1)}>
            Next
          </button>
        </div>
      </nav>
    </section>
  );
}
