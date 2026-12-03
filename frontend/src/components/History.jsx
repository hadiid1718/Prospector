function label(s) {
  const p = s.params || {};
  const items = p.mode === "freelancer" ? p.skills?.length ? p.skills : p.roles || [] : p.roles || [];
  const shown = items.slice(0, 2).join(", ");
  const more = items.length > 2 ? ` +${items.length - 2}` : "";
  return (shown + more) || "Search";
}

function when(iso) {
  const d = new Date(iso);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

export default function History({ items, activeId, onSelect, onDelete }) {
  if (!items.length) return null;
  return (
    <nav className="history" aria-label="Past searches">
      <h3>Past searches</h3>
      <ul>
        {items.map((s) => (
          <li key={s.id} className={s.id === activeId ? "active" : ""}>
            <button type="button" className="hist-main" onClick={() => onSelect(s.id)}>
              <span className="hist-title">{label(s)}</span>
              <span className="hist-sub">
                {s.params?.mode === "freelancer" ? "Freelance work" : "Clients"} · {when(s.created_at)} ·{" "}
                {s.status === "done" ? `${s.stats.found} results` : s.status}
              </span>
            </button>
            <button
              type="button"
              className="hist-del"
              aria-label={`Delete search ${label(s)}`}
              onClick={() => {
                if (window.confirm("Delete this search and its results?")) onDelete(s.id);
              }}
            >
              ×
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}
