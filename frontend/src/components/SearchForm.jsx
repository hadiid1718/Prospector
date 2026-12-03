import { useState } from "react";
import TagInput from "./TagInput.jsx";
import ChipSelect from "./ChipSelect.jsx";

const SENIORITY = ["Founder / Owner", "C-level", "VP", "Director", "Head of", "Manager", "Senior IC"];
const SIZES = ["1-10", "11-50", "51-200", "201-500", "501-1000", "1001-5000", "5000+"];
const SOURCES = [
  { value: "jobs", label: "Job listings" },
  { value: "posts", label: "Hiring posts" },
  { value: "people", label: "Potential clients" },
];

const BASE = {
  skills: [],
  roles: [],
  industries: [],
  locations: [],
  company_sizes: [],
  target_companies: [],
  keywords: [],
  exclude_keywords: [],
  seniority: [],
  offering: "",
  website_url: "",
  remote_only: false,
  max_leads: 25,
  require_contact: true,
  skip_previously_found: true,
};
const DEFAULTS = {
  freelancer: { ...BASE, sources: ["jobs", "posts"] },
  business: { ...BASE, sources: ["people"] },
};

export default function SearchForm({ mode, initial, onSubmit, busy, disabledReason }) {
  const freelancer = mode === "freelancer";
  const [f, setF] = useState({ ...DEFAULTS[mode], ...(initial || {}) });
  const [showMore, setShowMore] = useState(false);
  const set = (k) => (v) => setF((s) => ({ ...s, [k]: v }));

  const ready = freelancer ? f.skills.length > 0 && f.sources.length > 0 : f.roles.length > 0;

  const submit = (e) => {
    e.preventDefault();
    if (!ready || busy) return;
    onSubmit({ ...f, mode, sources: freelancer ? f.sources : ["people"] });
  };

  return (
    <form className="brief" onSubmit={submit}>
      <h2>{freelancer ? "Find work" : "Find clients"}</h2>

      {freelancer ? (
        <>
          <TagInput
            label="Your skills"
            required
            values={f.skills}
            onChange={set("skills")}
            placeholder="e.g. React, Node.js, UI design"
            hint="Press Enter or comma after each skill."
          />
          <ChipSelect label="Where to look" options={SOURCES} values={f.sources} onChange={set("sources")} />
          <TagInput label="Locations" values={f.locations} onChange={set("locations")} placeholder="e.g. Dubai, London" />
          <label className="check">
            <input type="checkbox" checked={f.remote_only} onChange={(e) => set("remote_only")(e.target.checked)} />
            <span>Remote work only</span>
          </label>
          <div className="field">
            <label className="field-label" htmlFor="offering">About you</label>
            <textarea
              id="offering"
              rows={3}
              maxLength={1500}
              value={f.offering}
              onChange={(e) => set("offering")(e.target.value)}
              placeholder="Two lines on your experience and the work you want. The Lead Qualifier uses this to rank results."
            />
          </div>
        </>
      ) : (
        <>
          <TagInput
            label="Target roles"
            required
            values={f.roles}
            onChange={set("roles")}
            placeholder="e.g. CTO, Head of Procurement"
            hint="Press Enter or comma after each role. Add as many as you like."
          />
          <TagInput label="Locations" values={f.locations} onChange={set("locations")} placeholder="e.g. Dubai, Riyadh, Karachi" />
          <TagInput label="Industries" values={f.industries} onChange={set("industries")} placeholder="e.g. Real estate, Logistics" />
          <div className="field">
            <label className="field-label" htmlFor="site">Your website</label>
            <input id="site" type="text" inputMode="url" value={f.website_url}
                   onChange={(e) => set("website_url")(e.target.value)} placeholder="yourproduct.com" />
            <p className="hint">The agents read it to understand what you sell.</p>
          </div>
          <div className="field">
            <label className="field-label" htmlFor="offering">What are you selling?</label>
            <textarea
              id="offering"
              rows={3}
              maxLength={1500}
              value={f.offering}
              onChange={(e) => set("offering")(e.target.value)}
              placeholder="One or two lines. The Lead Qualifier uses this to score how well each person fits."
            />
          </div>
        </>
      )}

      <div className="field">
        <label className="field-label" htmlFor="max">
          Results to return: <strong>{f.max_leads}</strong>
        </label>
        <input id="max" type="range" min="5" max="100" step="5" value={f.max_leads}
               onChange={(e) => set("max_leads")(Number(e.target.value))} />
      </div>

      <label className="check">
        <input type="checkbox" checked={f.require_contact}
               onChange={(e) => set("require_contact")(e.target.checked)} />
        <span>Only return results with an email or phone</span>
      </label>

      <button type="button" className="link" onClick={() => setShowMore((s) => !s)} aria-expanded={showMore}>
        {showMore ? "Hide extra filters" : "More filters"}
      </button>

      {showMore && (
        <div className="more">
          {freelancer ? (
            <>
              <TagInput label="Job titles you offer" values={f.roles} onChange={set("roles")} placeholder="e.g. Frontend developer" />
              <TagInput label="Industries" values={f.industries} onChange={set("industries")} placeholder="e.g. Fintech, Health" />
            </>
          ) : (
            <>
              <ChipSelect label="Seniority" options={SENIORITY} values={f.seniority} onChange={set("seniority")} />
              <ChipSelect label="Company size (employees)" options={SIZES} values={f.company_sizes} onChange={set("company_sizes")} />
              <TagInput label="Target companies" values={f.target_companies} onChange={set("target_companies")} placeholder="Only these companies" />
            </>
          )}
          <TagInput label="Must mention" values={f.keywords} onChange={set("keywords")} placeholder="e.g. SaaS, ERP" />
          <TagInput label="Exclude" values={f.exclude_keywords} onChange={set("exclude_keywords")} placeholder="e.g. intern, unpaid, recruiter" />
          <label className="check">
            <input type="checkbox" checked={f.skip_previously_found}
                   onChange={(e) => set("skip_previously_found")(e.target.checked)} />
            <span>Skip results from earlier searches</span>
          </label>
        </div>
      )}

      <button className="primary" type="submit" disabled={!ready || busy || !!disabledReason}>
        {busy ? "Search running…" : freelancer ? "Find work" : "Find leads"}
      </button>
      {disabledReason && <p className="warn">{disabledReason}</p>}
    </form>
  );
}
