import { useEffect, useState } from "react";
import { api } from "../api.js";
import TagInput from "./TagInput.jsx";

const EMPTY = {
  full_name: "", role: "", business_name: "", website: "", signature: "", postal_address: "",
  calendly_url: "", portfolio_links: [], proof_points: "", rates: "", availability: "",
};

export default function SenderForm({ missing, onSaved, onError }) {
  const [f, setF] = useState(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    api.getSender().then((d) => setF({ ...EMPTY, ...d })).catch((e) => onError(e.message));
  }, [onError]);

  if (!f) return <p className="sub">Loading…</p>;
  const set = (k) => (v) => { setSaved(false); setF((s) => ({ ...s, [k]: v })); };
  const input = (k, label, props = {}) => (
    <div className="field">
      <label className="field-label" htmlFor={`s-${k}`}>{label}</label>
      <input id={`s-${k}`} type="text" value={f[k]} onChange={(e) => set(k)(e.target.value)} {...props} />
    </div>
  );

  const save = async (e) => {
    e.preventDefault();
    setSaving(true);
    try {
      await api.saveSender(f);
      setSaved(true);
      onSaved();
    } catch (ex) {
      onError(ex.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="panel" onSubmit={save}>
      <h3>About you</h3>
      <p className="hint">The writers can only use facts from this section. Anything missing here is left out of emails, never invented.</p>
      {missing.length > 0 && <p className="warn">Still needed to draft emails: {missing.join(", ")}.</p>}
      <div className="grid2">
        {input("full_name", "Your name")}
        {input("role", "Your role or title")}
        {input("business_name", "Business name")}
        {input("website", "Website")}
      </div>
      <div className="field">
        <label className="field-label" htmlFor="s-addr">Postal address</label>
        <input id="s-addr" type="text" value={f.postal_address} onChange={(e) => set("postal_address")(e.target.value)} placeholder="Shown in every email, as anti-spam law requires" />
      </div>
      <div className="field">
        <label className="field-label" htmlFor="s-proof">Proof points</label>
        <textarea id="s-proof" rows={5} value={f.proof_points} onChange={(e) => set("proof_points")(e.target.value)}
                  placeholder="Real results, clients, years of experience, case studies. One per line." />
      </div>
      <TagInput label="Portfolio links" values={f.portfolio_links} onChange={set("portfolio_links")} placeholder="https://…" hint="Used as background. Links are not put in first emails." />
      <div className="grid2">
        {input("rates", "Rates (optional)")}
        {input("availability", "Availability (optional)")}
      </div>
      {input("calendly_url", "Calendly link", { placeholder: "https://calendly.com/you/intro", inputMode: "url" })}
      <div className="field">
        <label className="field-label" htmlFor="s-sig">Signature (optional)</label>
        <textarea id="s-sig" rows={3} value={f.signature} onChange={(e) => set("signature")(e.target.value)} placeholder="Leave empty to use your name, role and website." />
      </div>
      <div className="editor-actions">
        <button className="primary" type="submit" disabled={saving}>{saving ? "Saving…" : "Save"}</button>
        {saved && <span className="ok-note">Saved</span>}
      </div>
    </form>
  );
}