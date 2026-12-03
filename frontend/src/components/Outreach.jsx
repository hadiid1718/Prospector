import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import GmailCard from "./GmailCard.jsx";
import SenderForm from "./SenderForm.jsx";
import SendingSettings from "./SendingSettings.jsx";
import Suppression from "./Suppression.jsx";
import Review from "./Review.jsx";

function StatusStrip({ ov, onChanged, onError }) {
  if (!ov) return null;
  const t = ov.today;
  const toggle = async () => {
    try {
      await (t.paused ? api.resume() : api.pause());
      onChanged();
    } catch (e) {
      onError(e.message);
    }
  };
  return (
    <div className="strip" role="status">
      <div>
        <strong>{t.sent_today}</strong> of <strong>{t.cap}</strong> sent today
        <span className="sub"> · day {t.ramp_day} of ramp-up · {t.window_open ? "inside" : "outside"} send window ({t.window})</span>
      </div>
      <div className="strip-right">
        <span className={"chipstat " + (ov.gmail.connected ? "good" : "bad")}>
          {ov.gmail.connected ? `Gmail: ${ov.gmail.email}` : "Gmail not connected"}
        </span>
        <button type="button" className="secondary" onClick={toggle}>{t.paused ? "Resume sending" : "Pause sending"}</button>
      </div>
      {t.paused && <p className="warn full">Sending is paused. {t.paused_reason}</p>}
      {t.warnings.map((w) => <p key={w} className="hint full">{w}</p>)}
    </div>
  );
}

function Campaigns({ onOpen, onError }) {
  const [rows, setRows] = useState(null);
  const load = useCallback(() => api.listCampaigns().then(setRows).catch((e) => onError(e.message)), [onError]);
  useEffect(() => { load(); }, [load]);

  const remove = async (c) => {
    if (!window.confirm("Delete this campaign and its drafts?")) return;
    try {
      await api.deleteCampaign(c.id);
      load();
    } catch (e) {
      onError(e.message);
    }
  };

  if (!rows) return <p className="sub">Loading…</p>;
  if (!rows.length) return <p className="empty">No campaigns yet. Open a finished search and choose Draft emails.</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead><tr><th>Campaign</th><th>To review</th><th>Approved</th><th>Sent</th><th>Skipped</th><th /></tr></thead>
        <tbody>
          {rows.map((c) => {
            const n = c.counts;
            return (
              <tr key={c.id}>
                <td>
                  <button type="button" className="link" onClick={() => onOpen(c.id)}>{c.name}</button>
                  <div className="sub">{c.mode === "freelancer" ? "Proposals" : "Marketing"} · {new Date(c.created_at).toLocaleDateString()}</div>
                </td>
                <td>{(n.draft || 0) + (n.drafting || 0)}</td>
                <td>{(n.approved || 0) + (n.sending || 0)}</td>
                <td>{(n.sent || 0) + (n.bounced || 0) + (n.unsubscribed || 0)}</td>
                <td>{(n.skipped || 0) + (n.rejected || 0)}</td>
                <td><button type="button" className="mini" onClick={() => remove(c)}>Delete</button></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function Outreach({ mode, campaignId, onOpenCampaign, onError, initialTab }) {
  const [tab, setTab] = useState(initialTab || (campaignId ? "review" : "campaigns"));
  const [ov, setOv] = useState(null);

  const loadOv = useCallback(() => api.overview().then(setOv).catch((e) => onError(e.message)), [onError]);
  useEffect(() => {
    loadOv();
    const t = setInterval(loadOv, 15000);
    return () => clearInterval(t);
  }, [loadOv]);
  useEffect(() => { if (campaignId) setTab("review"); }, [campaignId]);
  useEffect(() => { if (initialTab) setTab(initialTab); }, [initialTab]);

  const missing = ov?.sender_missing?.[mode] || [];
  const setupNeeded = ov && (!ov.gmail.connected || missing.length > 0);

  return (
    <div className="outreach">
      <StatusStrip ov={ov} onChanged={loadOv} onError={onError} />
      {setupNeeded && tab !== "setup" && (
        <div className="banner">
          Before emails can be drafted or sent:{" "}
          {[!ov.gmail.connected && "connect Gmail", missing.length > 0 && "complete your profile"].filter(Boolean).join(" and ")}.{" "}
          <button type="button" className="link" onClick={() => setTab("setup")}>Open setup</button>
        </div>
      )}
      <div className="subtabs" role="tablist">
        {[["review", "Review"], ["campaigns", "Campaigns"], ["setup", "Setup"]].map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={"subtab" + (tab === k ? " on" : "")} onClick={() => setTab(k)}>
            {label}
          </button>
        ))}
      </div>

      {tab === "review" &&
        (campaignId ? (
          <Review campaignId={campaignId} onError={onError} onChanged={loadOv} />
        ) : (
          <p className="empty">Pick a campaign from the Campaigns tab, or draft emails from a finished search.</p>
        ))}
      {tab === "campaigns" && <Campaigns onOpen={(id) => { onOpenCampaign(id); setTab("review"); }} onError={onError} />}
      {tab === "setup" && (
        <div className="setup">
          {ov && <GmailCard gmail={ov.gmail} onChanged={loadOv} onError={onError} />}
          <SenderForm missing={missing} onSaved={loadOv} onError={onError} />
          <SendingSettings onSaved={loadOv} onError={onError} />
          <Suppression onError={onError} />
        </div>
      )}
    </div>
  );
}