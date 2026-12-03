const BASE = (import.meta.env.VITE_API_URL || "") + "/api";
const KEY = import.meta.env.VITE_API_KEY || "";

async function request(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (KEY) headers["X-API-Key"] = KEY;
  let res;
  try {
    res = await fetch(BASE + path, { ...options, headers });
  } catch {
    throw new Error("Can't reach the server. Is the backend running on port 8000?");
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
      else if (Array.isArray(body.detail)) detail = body.detail.map((d) => d.msg).join(", ");
    } catch {
      /* keep default */
    }
    throw new Error(detail);
  }
  return res.status === 204 ? null : res;
}

const json = async (path, options) => (await request(path, options)).json();

export const api = {
  config: () => json("/config"),
  getProfile: () => json("/profile"),
  saveProfile: (data) => json("/profile", { method: "PUT", body: JSON.stringify(data) }),
  listSearches: () => json("/searches"),
  getSearch: (id, params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).map(([key, value]) => [key, String(value)]),
    );
    const queryString = query.toString();
    const suffix = queryString ? `?${queryString}` : "";
    return json(`/searches/${id}${suffix}`);
  },
  createSearch: (params) => json("/searches", { method: "POST", body: JSON.stringify(params) }),
  deleteSearch: (id) => request(`/searches/${id}`, { method: "DELETE" }),
  // ---- outreach ----
  overview: () => json("/outreach/overview"),
  gmailAuthUrl: () => json("/gmail/auth-url"),
  gmailDisconnect: () => request("/gmail/disconnect", { method: "POST" }),
  getSender: () => json("/sender"),
  saveSender: (d) => json("/sender", { method: "PUT", body: JSON.stringify(d) }),
  getOutreachSettings: () => json("/outreach/settings"),
  saveOutreachSettings: (d) => json("/outreach/settings", { method: "PUT", body: JSON.stringify(d) }),
  pause: () => json("/outreach/pause", { method: "POST" }),
  resume: () => json("/outreach/resume", { method: "POST" }),
  countries: () => json("/outreach/countries"),
  createCampaign: (searchId, d) => json(`/searches/${searchId}/campaign`, { method: "POST", body: JSON.stringify(d) }),
  listCampaigns: () => json("/campaigns"),
  getCampaign: (id) => json(`/campaigns/${id}`),
  deleteCampaign: (id) => request(`/campaigns/${id}`, { method: "DELETE" }),
  patchEmail: (id, d) => json(`/emails/${id}`, { method: "PATCH", body: JSON.stringify(d) }),
  approveEmails: (ids) => json("/emails/approve", { method: "POST", body: JSON.stringify({ ids }) }),
  rejectEmail: (id) => json(`/emails/${id}/reject`, { method: "POST" }),
  regenerateEmail: (id, d) => json(`/emails/${id}/regenerate`, { method: "POST", body: JSON.stringify(d) }),
  testEmail: (id) => json(`/emails/${id}/test`, { method: "POST" }),
  listSuppression: () => json("/suppression"),
  addSuppression: (email) => json("/suppression", { method: "POST", body: JSON.stringify({ email }) }),
  removeSuppression: (email) => request(`/suppression/${encodeURIComponent(email)}`, { method: "DELETE" }),
  async downloadCsv(id) {
    const res = await request(`/searches/${id}/export.csv`);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `leads-${id}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  },
};