import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";

export default function Suppression({ onError }) {
  const [rows, setRows] = useState([]);
  const [email, setEmail] = useState("");

  const load = useCallback(() => api.listSuppression().then(setRows).catch((e) => onError(e.message)), [onError]);
  useEffect(() => { load(); }, [load]);

  const add = async (e) => {
    e.preventDefault();
    try {
      await api.addSuppression(email);
      setEmail("");
      load();
    } catch (ex) {
      onError(ex.message);
    }
  };
  const remove = async (addr) => {
    try {
      await api.removeSuppression(addr);
      load();
    } catch (ex) {
      onError(ex.message);
    }
  };

  return (
    <section className="panel">
      <h3>Do not contact</h3>
      <p className="hint">Unsubscribes, bounces and declines are added automatically and can't be removed. Add addresses of your own below.</p>
      <form className="ramp-row" onSubmit={add}>
        <input type="text" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@company.com" aria-label="Email to suppress" />
        <button type="submit" className="secondary" disabled={!email.trim()}>Add</button>
      </form>
      {rows.length === 0 ? (
        <p className="sub">Nobody yet.</p>
      ) : (
        <div className="table-wrap">
          <table className="small">
            <thead><tr><th>Address</th><th>Reason</th><th>Added</th><th /></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.email}>
                  <td>{r.email}</td>
                  <td>{r.reason}</td>
                  <td>{new Date(r.added_at).toLocaleDateString()}</td>
                  <td>{r.reason === "manual" && <button type="button" className="mini" onClick={() => remove(r.email)}>Remove</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}