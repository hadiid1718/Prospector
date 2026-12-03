# Run from the backend folder:  python tests/outreach_smoke.py
import os, sys, json, time, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import datetime, timezone, timedelta
from cryptography.fernet import Fernet
KEY = Fernet.generate_key().decode()
os.environ.update(DATABASE_PATH=os.path.join(tempfile.mkdtemp(), "smoke.db"), GEMINI_API_KEY="x", SERPER_API_KEY="x", RUN_SCHEDULER="false",
  TOKEN_ENCRYPTION_KEY=KEY, GOOGLE_CLIENT_ID="cid", GOOGLE_CLIENT_SECRET="sec", PUBLIC_BASE_URL="https://app.example.com")
from fastapi.testclient import TestClient
from app import db
from app.main import app
from app.outreach import store, drafting, gmail, scheduler, policy, compose, unsub

def ok(c, label):
    print(("PASS " if c else "FAIL ") + label)
    if not c: raise SystemExit(1)

with TestClient(app) as cl:
    # --- a finished freelancer search with leads
    params = {"mode":"freelancer","skills":["React"],"roles":[],"sources":["jobs","posts"],"locations":[],"max_leads":10,"require_contact":True,"skip_previously_found":True,"seniority":[],"industries":[],"company_sizes":[],"target_companies":[],"keywords":[],"exclude_keywords":[],"offering":"Frontend freelancer","website_url":"","remote_only":False}
    sid = db.create_search(params); db.update_search(sid, status="done", stage="done")
    L = [
     dict(linkedin_url="https://www.linkedin.com/jobs/view/a-1", full_name="Alice R", title="Talent Lead", company="Acme", location="Dubai, United Arab Emirates", snippet="React freelance role, remote friendly, building dashboards " * 2, kind="job", opening="React Developer"),
     dict(linkedin_url="https://www.linkedin.com/jobs/view/a-2", full_name="Alice R", title="Talent Lead", company="Acme", location="Dubai, United Arab Emirates", snippet="Node", kind="job", opening="Node Developer"),
     dict(linkedin_url="https://www.linkedin.com/in/hans", full_name="Hans M", title="CTO", company="Firma", location="Berlin, Germany", snippet="", kind="person", opening=""),
     dict(linkedin_url="https://www.linkedin.com/in/sup", full_name="Sue P", title="CEO", company="Sup", location="London, UK", snippet="", kind="person", opening=""),
     dict(linkedin_url="https://www.linkedin.com/posts/x_1", full_name="Jo Q", title="", company="Q Co", location="", snippet="", kind="post", opening="Need a React freelancer", ),
    ]
    emails = ["alice@acme.com","alice@acme.com","hans@firma.com","sue@sup.co.uk","jo@qco.io"]
    for l, e in zip(L, emails):
        db.insert_lead(sid, l)
    for lead, e, sc in zip(db.get_leads(sid, only_kept=False), emails, [80,60,70,50,90]):
        db.update_lead(lead["id"], email=e, score=sc, enriched=1)
    store.suppress("sue@sup.co.uk", "manual")

    # --- sender profile gating
    r = cl.post(f"/api/searches/{sid}/campaign", json={}); ok(r.status_code==400 and "sender profile" in r.json()["detail"], "campaign blocked until sender profile complete")
    r = cl.put("/api/sender", json={"full_name":"Hadi U","postal_address":"1 Main St, Islamabad","proof_points":"Built 12 React dashboards for SaaS clients; 5 years freelancing.","calendly_url":"http://bad"}); ok(r.status_code==422, "calendly must be https")
    r = cl.put("/api/sender", json={"full_name":"Hadi U","postal_address":"1 Main St, Islamabad","proof_points":"Built 12 React dashboards for SaaS clients; 5 years freelancing.","calendly_url":"https://calendly.com/hadi/intro"}); ok(r.status_code==200, "sender saved")

    # --- fake LLM
    def fake_generate(w, r_, mode):
        assert "SENDER FACTS" in w and "Built 12 React dashboards" in w
        return drafting.DraftOut(subject="React help for Acme", body="Hi Alice,\n\n" + "word " * 90 + "\n\nOpen to a quick chat?", issues=["Check the Acme detail"])
    drafting._generate = fake_generate
    r = cl.post(f"/api/searches/{sid}/campaign", json={"pitch":"fast dashboards"}); ok(r.status_code==201, "campaign created")
    cid = r.json()["id"]
    for _ in range(50):
        c = cl.get(f"/api/campaigns/{cid}").json()
        if c["counts"].get("drafting",0)==0: break
        time.sleep(0.1)
    cnt = c["counts"]; print("counts", cnt)
    ok(cnt.get("draft")==2 and cnt.get("skipped")==2, "2 drafts (Acme grouped + Jo), 2 skipped (Germany, suppressed)")
    notes = {e["to_email"]: e["note"] for e in c["emails"] if e["status"]=="skipped"}
    ok("Germany" in notes["hans@firma.com"] and "suppression" in notes["sue@sup.co.uk"], "skip reasons shown")
    acme = next(e for e in c["emails"] if e["to_email"]=="alice@acme.com")
    ok("Node Developer" in acme["context_auto"], "other Acme opening kept as context")
    jo = next(e for e in c["emails"] if e["to_email"]=="jo@qco.io")
    ok(jo["low_context"] and jo["country_flag"]=="unknown", "post lead flagged low context + unknown country")
    ok(acme["country_flag"]=="ok", "Dubai lead country ok")
    ok("<unique-link>" in c["footer"] and "Islamabad" in c["footer"], "footer preview has address and link")

    # --- edit / approve / gating
    ok(cl.patch(f"/api/emails/{acme['id']}", json={"subject":" "}).status_code==422, "empty subject rejected")
    r = cl.patch(f"/api/emails/{acme['id']}", json={"subject":"React help for Acme team"}); ok(r.json()["subject"].endswith("team"), "edit works")
    ok(cl.post("/api/emails/approve", json={"ids":[acme["id"]]}).json()["approved"]==1, "approve")
    r = cl.patch(f"/api/emails/{acme['id']}", json={"body":"Hi Alice,\n\nNew body text here " * 5}); ok(r.json()["status"]=="draft", "editing an approved email requires re-approval")
    cl.post("/api/emails/approve", json={"ids":[acme["id"], jo["id"]]})

    # --- scheduler
    sent = []
    def fake_send(msg, thread_id=None):
        sent.append(msg); return {"id": f"m{len(sent)}", "threadId": f"t{len(sent)}"}
    gmail.send = fake_send
    # A Wednesday at least 2 days ahead, 06:00 UTC = 11:00 in Karachi (inside the default window)
    d = (datetime.now(timezone.utc) + timedelta(days=2)).date()
    while d.weekday() != 2:
        d += timedelta(days=1)
    now = datetime(d.year, d.month, d.day, 6, 0, tzinfo=timezone.utc)
    ok(scheduler.tick(now)=="gmail_not_connected", "no send without Gmail")
    store.kv_set("gmail", {"email":"hadi@mydomain.com","token":Fernet(KEY.encode()).encrypt(b"rt").decode()})
    ok(scheduler.tick(now+timedelta(days=4))=="outside_window", "weekend blocked")
    ok(scheduler.tick(now-timedelta(hours=5))=="outside_window", "night blocked")
    ok(scheduler.tick(now)=="sent", "first email sent")
    ok(str(sent[0]["To"]).endswith("<jo@qco.io>"), "higher-scoring lead is sent first")
    ok(scheduler.tick(now+timedelta(seconds=5))=="waiting", "gap enforced between sends")
    ok(scheduler.tick(now+timedelta(minutes=5))=="sent", "second email after gap")
    m = next(x for x in sent if "alice@acme.com" in str(x["To"]))
    ok(str(m["To"]).endswith("<alice@acme.com>") and str(m["From"]).endswith("<hadi@mydomain.com>"), "headers To/From")
    ok("List-Unsubscribe-Post" in m and "https://app.example.com/u/" in m["List-Unsubscribe"], "one-click unsubscribe headers")
    text = m.get_content(); ok("1 Main St, Islamabad" in text and "Unsubscribe:" in text and "Hadi U" in text, "footer + signature in body")
    ok(scheduler.tick(now+timedelta(minutes=10))=="idle", "nothing left")
    st = policy.today_status(now); ok(st["cap"]==20 and st["sent_today"]==2 and st["ramp_day"]==1, "today status")

    # ramp
    s = policy.get_settings(); ok(policy.cap_for_day(14,s)==20 and policy.cap_for_day(15,s)==40 and policy.cap_for_day(22,s)==100 and policy.cap_for_day(60,s)==100, "ramp 20/40/100 boundaries")
    ok(policy.ramp_day(now+timedelta(days=14), s)==15, "ramp day counts from first send")

    # cap
    cfg = cl.get("/api/outreach/settings").json(); cfg["ramp"]=[{"from_day":1,"cap":2}]
    ok(cl.put("/api/outreach/settings", json=cfg).status_code==200, "settings saved")
    ok(cl.put("/api/outreach/settings", json={**cfg, "timezone":"Nope/Zone"}).status_code==422, "bad timezone rejected")
    ok(scheduler.tick(now+timedelta(minutes=20))=="cap_reached", "daily cap enforced")

    # --- unsubscribe
    tok = unsub.make_token(acme["id"])
    ok(cl.get(f"/u/{tok}").status_code==200 and "alice@acme.com" in cl.get(f"/u/{tok}").text, "unsubscribe page")
    ok(cl.get("/u/1.forged").status_code==404, "forged token rejected")
    r = cl.post(f"/u/{tok}"); ok(r.status_code==200 and "unsubscribed" in r.text.lower(), "unsubscribe POST (one-click)")
    ok(store.is_suppressed("alice@acme.com") and store.get_email(acme["id"])["status"]=="unsubscribed", "unsubscribed -> suppressed")
    ok(cl.delete("/api/suppression/alice@acme.com").status_code==409, "unsubscribe entries can't be removed")

    # --- bounce handling + brake
    jid = jo["id"]; ok(store.get_email(jid)["status"]=="sent", "Jo email sent")
    gmail.list_failure_threads = lambda days=14: [store.get_email(jid)["gmail_thread_id"]]
    gmail.connected = lambda: True
    ok(scheduler.check_bounces()==1 and store.get_email(jid)["status"]=="bounced" and store.is_suppressed("jo@qco.io"), "bounce -> bounced + suppressed")
    cfg2 = cl.get("/api/outreach/settings").json(); cfg2.update(bounce_brake_min_sent=5, bounce_brake_percent=2.0, ramp=[{"from_day":1,"cap":20}])
    cl.put("/api/outreach/settings", json=cfg2)
    for i in range(4):
        store.insert_email(campaign_id=cid, lead_id=1, to_email=f"x{i}@z.com", status="sent", sent_at=store.now_iso())
    ok(policy.check_bounce_brake()==True and cl.get("/api/outreach/settings").json()["paused"], "bounce brake pauses sending")
    ok(scheduler.tick(now)=="paused", "paused blocks sending")
    ok(cl.post("/api/outreach/resume").json()["paused"]==False, "resume")

    # --- suppression manual + cancel queued; regenerate; test send; delete rules
    ok(cl.post("/api/suppression", json={"email":"nope"}).status_code==422, "bad email rejected")
    ok(cl.post("/api/suppression", json={"email":"Foo@Bar.com"}).status_code==201 and cl.delete("/api/suppression/foo@bar.com").status_code==204, "manual suppression add/remove")
    drafting._generate = lambda w, r_, mode: (_ for _ in ()).throw(RuntimeError("llm down"))
    c = cl.get(f"/api/campaigns/{cid}").json()
    hans = next(e for e in c["emails"] if e["to_email"]=="hans@firma.com")
    ok(cl.post(f"/api/emails/{hans['id']}/regenerate", json={}).status_code==409, "can't regenerate skipped email")
    r = cl.post(f"/api/emails/{acme['id']}/test"); ok(r.status_code==200 and str(sent[-1]["Subject"]).startswith("[TEST] ") and str(sent[-1]["To"]).endswith("<hadi@mydomain.com>"), "test send goes to your own address")
    ok(cl.delete(f"/api/campaigns/{cid}").status_code==409, "campaign with sent emails can't be deleted")

    # --- OAuth
    store.kv_delete("gmail"); gmail.connected = lambda: bool(store.kv_get("gmail"))
    u = cl.get("/api/gmail/auth-url").json()["url"]; ok("client_id=cid" in u and "gmail.send" in u and "access_type=offline" in u, "auth url built")
    r = cl.get("/api/gmail/callback?code=abc&state=wrong", follow_redirects=False); ok(r.status_code in (302,307) and "gmail=error" in r.headers["location"], "bad OAuth state rejected")
    ok(gmail.status()["connected"]==False, "still disconnected")

# crash recovery: 'sending' must not be resent
eid = store.insert_email(campaign_id=cid, lead_id=1, to_email="crash@z.com", status="sending")
store.init_schema(); e = store.get_email(eid); ok(e["status"]=="failed" and "Sent folder" in e["note"], "interrupted send is not retried automatically")
print("ALL PASSED")