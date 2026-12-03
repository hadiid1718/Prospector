import { useEffect, useState } from "react";
import { api } from "../api.js";

export default function SendingSettings({ onSaved, onError }) {
  const [s, setS] = useState(null);
  const [countries, setCountries] = useState([]);
  const [pick, setPick] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    api.getOutreachSettings().then(setS).catch((e) => onError(e.message));
    api.countries().then(setCountries).catch(() => {});
  }, [onError]);

  if (!s) return <p className="sub">Loading…</p>;
  const set = (k, v) => { setSaved(false); setS((x) => ({ ...x, [k]: v })); };
  const num = (k) => (e) => set(k, e.target.value === "" ? "" : Number(e.target.value));
  const setStage = (i, k, v) => set("ramp", s.ramp.map((r, j) => (j === i ? { ...r, [k]: v === "" ? "" : Number(v) } : r)));
  const nameOf = (iso) => countries.find((c) => c.iso === iso)?.name || iso;

  const save = async (e) => {
    e.preventDefault();
    setSaving(true);
    try {
      setS(await api.saveOutreachSettings(s));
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
      <h3>Sending limits</h3>
      <p className="hint">
        New domains need a slow start. The daily limit steps up on the days you set, counted from your first send.
        Sending pauses on its own if bounces go over the limit below.
      </p>

      <div className="field">
        <span className="field-label">Daily limit by day</span>
        {s.ramp.map((r, i) => (
          <div className="ramp-row" key={i}>
            <label>From day <input type="number" min="1" value={r.from_day} disabled={i === 0} onChange={(e) => setStage(i, "from_day", e.target.value)} /></label>
            <label>send up to <input type="number" min="1" max="500" value={r.cap} onChange={(e) => setStage(i, "cap", e.target.value)} /> a day</label>
            {i > 0 && <button type="button" className="mini" onClick={() => set("ramp", s.ramp.filter((_, j) => j !== i))}>Remove</button>}
          </div>
        ))}
        <button type="button" className="link" onClick={() => set("ramp", [...s.ramp, { from_day: (s.ramp.at(-1)?.from_day || 1) + 7, cap: (s.ramp.at(-1)?.cap || 20) * 2 }])}>Add a step</button>
      </div>

      <div className="grid2">
        <div className="field">
          <label className="field-label" htmlFor="tz">Your timezone</label>
          <input id="tz" type="text" value={s.timezone} onChange={(e) => set("timezone", e.target.value)} placeholder="e.g. Asia/Karachi" />
        </div>
        <div className="field">
          <span className="field-label">Send window (hours)</span>
          <div className="ramp-row">
            <input type="number" min="0" max="23" value={s.window_start} onChange={num("window_start")} aria-label="Start hour" />
            to
            <input type="number" min="1" max="24" value={s.window_end} onChange={num("window_end")} aria-label="End hour" />
          </div>
        </div>
      </div>
      <label className="check">
        <input type="checkbox" checked={s.weekdays_only} onChange={(e) => set("weekdays_only", e.target.checked)} />
        <span>Weekdays only</span>
      </label>

      <div className="grid2">
        <div className="field">
          <span className="field-label">Seconds between sends</span>
          <div className="ramp-row">
            <input type="number" min="10" value={s.min_gap_seconds} onChange={num("min_gap_seconds")} aria-label="Minimum seconds" />
            to
            <input type="number" min="10" value={s.max_gap_seconds} onChange={num("max_gap_seconds")} aria-label="Maximum seconds" />
          </div>
        </div>
        <div className="field">
          <span className="field-label">Pause if bounces exceed</span>
          <div className="ramp-row">
            <input type="number" min="0.5" max="20" step="0.5" value={s.bounce_brake_percent} onChange={num("bounce_brake_percent")} aria-label="Bounce percent" />
            % after
            <input type="number" min="5" value={s.bounce_brake_min_sent} onChange={num("bounce_brake_min_sent")} aria-label="Minimum sent" />
            sends
          </div>
        </div>
      </div>

      <div className="field">
        <span className="field-label">Countries to skip</span>
        <p className="hint">
          Some countries require consent before even business cold email. Leads in these countries are never drafted.
          This is a safety default, not legal advice.
        </p>
        <div className="chips">
          {s.blocked_countries.map((iso) => (
            <span className="tag" key={iso}>
              {nameOf(iso)}
              <button type="button" aria-label={`Remove ${nameOf(iso)}`} onClick={() => set("blocked_countries", s.blocked_countries.filter((x) => x !== iso))}>×</button>
            </span>
          ))}
        </div>
        <div className="ramp-row">
          <select value={pick} onChange={(e) => setPick(e.target.value)} aria-label="Country to skip">
            <option value="">Add a country…</option>
            {countries.filter((c) => !s.blocked_countries.includes(c.iso)).map((c) => <option key={c.iso} value={c.iso}>{c.name}</option>)}
          </select>
          <button type="button" className="secondary" disabled={!pick} onClick={() => { set("blocked_countries", [...s.blocked_countries, pick]); setPick(""); }}>Add</button>
        </div>
      </div>

      <div className="editor-actions">
        <button className="primary" type="submit" disabled={saving}>{saving ? "Saving…" : "Save"}</button>
        {saved && <span className="ok-note">Saved</span>}
      </div>
    </form>
  );
}