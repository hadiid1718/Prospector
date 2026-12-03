import { useEffect, useRef, useState } from "react";

const ANGLES = [
  { value: "problem_insight_offer", label: "Problem, insight, offer" },
  { value: "proof_led", label: "Lead with proof" },
  { value: "question_led", label: "Lead with a question" },
];

export default function DraftDialog({ search, onClose, onCreate }) {
  const freelancer = search.params.mode === "freelancer";
  const withEmail = search.stats?.with_email ?? search.leads.filter((l) => l.email).length;
  const [pitch, setPitch] = useState("");
  const [angles, setAngles] = useState(["problem_insight_offer"]);
  const [minScore, setMinScore] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const first = useRef(null);

  useEffect(() => {
    first.current?.focus();
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const toggle = (v) => setAngles((a) => (a.includes(v) ? a.filter((x) => x !== v) : [...a, v]));

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      await onCreate({ pitch, angles, min_score: minScore });
    } catch (ex) {
      setErr(ex.message);
      setBusy(false);
    }
  };

  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <form className="dialog" role="dialog" aria-modal="true" aria-labelledby="dd-title" onSubmit={submit}>
        <h2 id="dd-title">Draft emails</h2>
        <p className="sub">
          {withEmail} result{withEmail === 1 ? "" : "s"} with an email. Several results at one company share one email.
          You review every first email before anything is sent.
        </p>

        <div className="field">
          <label className="field-label" htmlFor="pitch">
            {freelancer ? "Anything to stress? (optional)" : "Pitch angle (optional)"}
          </label>
          <textarea
            id="pitch"
            ref={first}
            rows={3}
            maxLength={1500}
            value={pitch}
            onChange={(e) => setPitch(e.target.value)}
            placeholder={
              freelancer
                ? "e.g. I can start next week and I've built similar dashboards."
                : "e.g. We cut onboarding time for logistics teams. Lead with that."
            }
          />
        </div>

        {!freelancer && (
          <fieldset className="field">
            <legend className="field-label">Email angles</legend>
            <p className="hint">With more than one, emails are split between them so you can compare replies later.</p>
            <div className="chips">
              {ANGLES.map((a) => (
                <button type="button" key={a.value} className={"chip" + (angles.includes(a.value) ? " on" : "")}
                        aria-pressed={angles.includes(a.value)} onClick={() => toggle(a.value)}>
                  {a.label}
                </button>
              ))}
            </div>
          </fieldset>
        )}

        <div className="field">
          <label className="field-label" htmlFor="ms">Minimum fit score: <strong>{minScore}</strong></label>
          <input id="ms" type="range" min="0" max="90" step="5" value={minScore} onChange={(e) => setMinScore(Number(e.target.value))} />
        </div>

        {err && <p className="warn" role="alert">{err}</p>}
        <div className="dialog-actions">
          <button type="button" className="secondary" onClick={onClose}>Cancel</button>
          <button type="submit" className="primary" disabled={busy || !withEmail}>{busy ? "Creating…" : "Create drafts"}</button>
        </div>
      </form>
    </div>
  );
}