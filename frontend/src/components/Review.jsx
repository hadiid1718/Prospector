import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api.js";

const STATUS_LABEL = {
  drafting: "Writing…", draft: "Needs review", approved: "Approved, queued", sending: "Sending",
  sent: "Sent", bounced: "Bounced", unsubscribed: "Unsubscribed", rejected: "Rejected",
  skipped: "Skipped", failed: "Failed",
};
const FILTERS = [
  { key: "review", label: "To review", match: (s) => s === "draft" || s === "drafting" || s === "failed" },
  { key: "queued", label: "Approved", match: (s) => s === "approved" || s === "sending" },
  { key: "sent", label: "Sent", match: (s) => ["sent", "bounced", "unsubscribed"].includes(s) },
  { key: "other", label: "Skipped or rejected", match: (s) => s === "skipped" || s === "rejected" },
  { key: "all", label: "All", match: () => true },
];
const EDITABLE = new Set(["draft", "approved", "rejected", "failed"]);

export default function Review({ campaignId, onError, onChanged }) {
  const [c, setC] = useState(null);
  const [filter, setFilter] = useState("review");
  const [sel, setSel] = useState(null);
  const [checked, setChecked] = useState(new Set());
  const load = useCallback(async () => {
    try {
      const data = await api.getCampaign(campaignId);
      setC(data);
      return data;
    } catch (e) {
      onError(e.message);
    }
  }, [campaignId, onError]);

  useEffect(() => {
    setC(null);
    setSel(null);
    setChecked(new Set());
    load();
  }, [campaignId, load]);

  // Keep polling while drafts are still being written
  useEffect(() => {
    if (!c || (c.counts.drafting || 0) === 0) return undefined;
    const t = setTimeout(load, 3000);
    return () => clearTimeout(t);
  }, [c, load]);

  const refresh = async () => {
    await load();
    onChanged?.();
  };

  const emails = c?.emails || [];
  const f = FILTERS.find((x) => x.key === filter);
  const rows = useMemo(() => emails.filter((e) => f.match(e.status)), [emails, f]);
  const counts = useMemo(
    () => Object.fromEntries(FILTERS.map((x) => [x.key, emails.filter((e) => x.match(e.status)).length])),
    [emails]
  );
  const current = emails.find((e) => e.id === sel) || null;
  const approvable = rows.filter((e) => e.status === "draft");

  const toggleCheck = (id) =>
    setChecked((s) => {
      const n = new Set(s);
      n.has(id) ? n.delete(id) : n.add(id);
      return n;
    });

  const approveChecked = async () => {
    try {
      await api.approveEmails([...checked]);
      setChecked(new Set());
      refresh();
    } catch (e) {
      onError(e.message);
    }
  };

  if (!c) return <p className="sub">Loading…</p>;

  return (
    <div className="review">
      <div className="review-head">
        <div>
          <h2>{c.name}</h2>
          <p className="sub">
            {c.mode === "freelancer" ? "Proposals for work" : "Marketing outreach"} · {c.counts.total || 0} contacts
            {(c.counts.drafting || 0) > 0 && ` · writing ${c.counts.drafting} drafts…`}
          </p>
        </div>
      </div>

      <div className="filters" role="tablist" aria-label="Filter emails">
        {FILTERS.map((x) => (
          <button key={x.key} type="button" role="tab" aria-selected={filter === x.key}
                  className={"filter" + (filter === x.key ? " on" : "")} onClick={() => setFilter(x.key)}>
            {x.label} <span className="count">{counts[x.key]}</span>
          </button>
        ))}
      </div>

      <div className="split">
        <div className="list">
          {filter === "review" && approvable.length > 0 && (
            <div className="bulk">
              <label className="check">
                <input type="checkbox"
                       checked={approvable.every((e) => checked.has(e.id))}
                       onChange={(ev) => setChecked(ev.target.checked ? new Set(approvable.map((e) => e.id)) : new Set())} />
                <span>Select all</span>
              </label>
              <button type="button" className="secondary" disabled={!checked.size} onClick={approveChecked}>
                Approve {checked.size || ""} selected
              </button>
            </div>
          )}
          {rows.length === 0 && <p className="empty">Nothing here.</p>}
          {rows.map((e) => (
            <div key={e.id} className={"row" + (sel === e.id ? " active" : "")}>
              {e.status === "draft" && (
                <input type="checkbox" aria-label={`Select ${e.to_email}`} checked={checked.has(e.id)} onChange={() => toggleCheck(e.id)} />
              )}
              <button type="button" className="row-main" onClick={() => setSel(e.id)}>
                <span className="row-to">{e.to_name || e.to_email}</span>
                <span className="row-sub">{e.subject || e.note || e.to_email}</span>
                <span className="row-meta">
                  <span className={`st st-${e.status}`}>{STATUS_LABEL[e.status] || e.status}</span>
                  {e.low_context && <span className="flag">Low context</span>}
                  {e.country_flag === "unknown" && e.status === "draft" && <span className="flag">Country unknown</span>}
                  {e.issues.length > 0 && e.status === "draft" && <span className="flag">{e.issues.length} to check</span>}
                </span>
              </button>
            </div>
          ))}
        </div>

        <div className="editor-wrap">
          {current ? (
            <Editor key={`${current.id}-${current.updated_at}`} email={current} campaign={c} onError={onError} onDone={refresh} />
          ) : (
            <p className="empty">Select an email to read, edit and approve it.</p>
          )}
        </div>
      </div>
    </div>
  );
}

function Editor({ email, campaign, onError, onDone }) {
  const [subject, setSubject] = useState(email.subject);
  const [body, setBody] = useState(email.body);
  const [ctx, setCtx] = useState(email.extra_context || "");
  const [instr, setInstr] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState("");
  const editable = EDITABLE.has(email.status);
  const dirty = subject !== email.subject || body !== email.body;
  const words = body.trim() ? body.trim().split(/\s+/).length : 0;

  const run = async (label, fn) => {
    setBusy(label);
    setMsg("");
    try {
      await fn();
    } catch (e) {
      onError(e.message);
    } finally {
      setBusy("");
    }
  };

  const save = () => run("save", async () => {
    await api.patchEmail(email.id, { subject, body });
    await onDone();
  });
  const approve = () => run("approve", async () => {
    if (dirty) await api.patchEmail(email.id, { subject, body });
    await api.approveEmails([email.id]);
    await onDone();
  });
  const reject = () => run("reject", async () => { await api.rejectEmail(email.id); await onDone(); });
  const regen = () => run("regen", async () => {
    await api.regenerateEmail(email.id, { extra_context: ctx, instruction: instr });
    await onDone();
  });
  const test = () => run("test", async () => {
    if (dirty) await api.patchEmail(email.id, { subject, body });
    const r = await api.testEmail(email.id);
    setMsg(`Test sent to ${r.sent_to}`);
  });

  if (email.status === "drafting") return <p className="empty">Writing this draft…</p>;

  return (
    <div className="editor">
      <div className="editor-top">
        <div>
          <div className="row-to">{email.to_name || "Recipient"} &lt;{email.to_email}&gt;</div>
          <div className="sub">
            {STATUS_LABEL[email.status]}
            {email.to_country && ` · ${email.to_country}`}
            {email.angle && email.angle !== "proposal" && ` · angle: ${email.angle.replaceAll("_", " ")}`}
          </div>
        </div>
      </div>

      {email.note && <p className="warn">{email.note}</p>}
      {email.issues.length > 0 && (
        <ul className="issues" aria-label="Things to check">
          {email.issues.map((i, k) => <li key={k}>{i}</li>)}
        </ul>
      )}

      <div className="field">
        <label className="field-label" htmlFor="subj">Subject</label>
        <input id="subj" type="text" value={subject} disabled={!editable} onChange={(e) => setSubject(e.target.value)} />
      </div>
      <div className="field">
        <label className="field-label" htmlFor="body">Message <span className="muted">({words} words)</span></label>
        <textarea id="body" rows={12} value={body} disabled={!editable} onChange={(e) => setBody(e.target.value)} />
      </div>
      <div className="appended" aria-label="Added automatically">
        <p className="hint">Added automatically after your message:</p>
        <pre>{campaign.signature}{"\n\n--\n"}{campaign.footer}</pre>
      </div>

      {editable && (
        <div className="regen">
          <label className="field-label" htmlFor="ctx">
            {email.low_context ? "Paste the job description or post for a sharper draft" : "Extra context (optional)"}
          </label>
          <textarea id="ctx" rows={3} value={ctx} onChange={(e) => setCtx(e.target.value)} placeholder="Job description, the post text, or notes about this company." />
          <div className="regen-row">
            <input type="text" value={instr} onChange={(e) => setInstr(e.target.value)} placeholder="Optional instruction, e.g. shorter, more formal" />
            <button type="button" className="secondary" disabled={!!busy} onClick={regen}>{busy === "regen" ? "Rewriting…" : "Regenerate"}</button>
          </div>
        </div>
      )}

      {editable && (
        <div className="editor-actions">
          {email.status !== "approved" && (
            <button type="button" className="primary" disabled={!!busy || !subject.trim() || !body.trim()} onClick={approve}>
              {busy === "approve" ? "Approving…" : dirty ? "Save and approve" : "Approve"}
            </button>
          )}
          {email.status === "approved" && <span className="ok-note">Approved. It will send within your daily limit.</span>}
          <button type="button" className="secondary" disabled={!!busy || !dirty} onClick={save}>Save edits</button>
          <button type="button" className="secondary" disabled={!!busy} onClick={test}>Send test to me</button>
          <button type="button" className="secondary danger" disabled={!!busy} onClick={reject}>Reject</button>
          {msg && <span className="ok-note">{msg}</span>}
        </div>
      )}
    </div>
  );
}