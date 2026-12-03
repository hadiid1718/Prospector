import { useState } from "react";
import { api } from "../api.js";

export default function GmailCard({ gmail, onChanged, onError }) {
  const [busy, setBusy] = useState(false);

  const connect = async () => {
    setBusy(true);
    try {
      const { url } = await api.gmailAuthUrl();
      window.location.href = url;
    } catch (e) {
      onError(e.message);
      setBusy(false);
    }
  };
  const disconnect = async () => {
    if (!window.confirm("Disconnect Gmail? Queued emails will stop sending until you reconnect.")) return;
    try {
      await api.gmailDisconnect();
      onChanged();
    } catch (e) {
      onError(e.message);
    }
  };

  return (
    <section className="panel">
      <h3>Gmail</h3>
      {!gmail.configured || !gmail.encryption_key ? (
        <>
          <p>The server needs Google credentials before you can connect. Add these to <code>backend/.env</code> and restart:</p>
          <ul className="plain">
            {!gmail.configured && <li><code>GOOGLE_CLIENT_ID</code> and <code>GOOGLE_CLIENT_SECRET</code></li>}
            {!gmail.encryption_key && <li><code>TOKEN_ENCRYPTION_KEY</code> (a generated key, see <code>.env.example</code>)</li>}
          </ul>
        </>
      ) : gmail.connected ? (
        <>
          <p>Sending from <strong>{gmail.email}</strong>.</p>
          {gmail.error && <p className="warn">{gmail.error}</p>}
          <button type="button" className="secondary" onClick={disconnect}>Disconnect</button>
        </>
      ) : (
        <>
          <p>Connect the Gmail account on your outreach domain. You grant permission to send, and to read mail so bounces can be detected.</p>
          {gmail.error && <p className="warn">{gmail.error}</p>}
          <button type="button" className="primary" disabled={busy} onClick={connect}>{busy ? "Opening Google…" : "Connect Gmail"}</button>
        </>
      )}
    </section>
  );
}