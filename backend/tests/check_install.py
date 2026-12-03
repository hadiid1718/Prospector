# Run from the backend folder:  python tests/check_install.py
# Reports any outreach file that is missing, too short (likely cut off), or missing expected functions.
import importlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# module -> (approx. minimum size in bytes, names it must define)
EXPECTED = {
    "app.auth": (250, ["require_key"]),
    "app.outreach.countries": (5300, ["COUNTRIES", "ISO_SET", "ISO_NAME", "flag_for", "from_location", "from_email_tld"]),
    "app.outreach.store": (11000, [
        "init_schema", "now_iso", "kv_get", "kv_set", "kv_delete", "get_sender", "save_sender", "get_lead",
        "create_campaign", "get_campaign", "set_campaign_status", "campaign_counts", "list_campaigns",
        "delete_campaign", "campaign_has_sent", "insert_email", "update_email", "get_email", "list_emails",
        "emails_by_thread", "drafting_remaining", "claim_next_approved", "already_handled", "sent_between",
        "first_sent_at", "sent_and_bounced_since", "cancel_unsent_for", "is_suppressed", "suppress",
        "list_suppression", "remove_suppression", "log_event"]),
    "app.outreach.policy": (5100, [
        "OutreachSettings", "get_settings", "save_settings", "day_bounds_utc", "window_open", "ramp_day",
        "cap_for_day", "today_status", "check_bounce_brake"]),
    "app.outreach.unsub": (1400, ["make_token", "verify", "url_for", "perform"]),
    "app.outreach.compose": (1900, ["footer_text", "signature_text", "full_text", "build_message"]),
    "app.outreach.gmail": (8900, [
        "GmailError", "GmailAuthError", "GmailTransient", "configured", "connected", "connected_email", "status",
        "auth_url", "handle_callback", "disconnect", "send", "list_failure_threads"]),
    "app.outreach.drafting": (10000, [
        "ANGLES", "BUSINESS_ANGLES", "DraftOut", "missing_sender_fields", "build_prompts", "_generate",
        "_post_check", "run_draft", "submit"]),
    "app.outreach.campaigns": (3200, ["CampaignError", "create_from_search"]),
    "app.outreach.scheduler": (3500, ["tick", "check_bounces", "run_forever"]),
    "app.outreach.routes": (11000, ["router", "public"]),
}

problems = 0
for mod, (min_size, names) in EXPECTED.items():
    path = os.path.join(ROOT, *mod.split(".")) + ".py"
    if not os.path.isfile(path):
        print(f"MISSING   {os.path.relpath(path, ROOT)}  (file not found; check the name and folder)")
        problems += 1
        continue
    size = os.path.getsize(path)
    notes = []
    if size < min_size:
        notes.append(f"only {size} bytes, expected about {min_size}+ (probably cut off)")
    try:
        m = importlib.import_module(mod)
        absent = [n for n in names if not hasattr(m, n)]
        if absent:
            notes.append("missing: " + ", ".join(absent))
    except Exception as e:  # noqa: BLE001
        notes.append(f"won't import: {type(e).__name__}: {e}")
    if notes:
        problems += 1
        print(f"PROBLEM   {os.path.relpath(path, ROOT)}  ->  " + "; ".join(notes))
    else:
        print(f"ok        {os.path.relpath(path, ROOT)}  ({size} bytes)")

init = os.path.join(ROOT, "app", "outreach", "__init__.py")
print(("ok        " if os.path.isfile(init) else "MISSING   ") + os.path.relpath(init, ROOT))
main = os.path.join(ROOT, "app", "main.py")
txt = open(main, encoding="utf-8").read() if os.path.isfile(main) else ""
for needle in ("outreach_routes.router", "outreach_routes.public", "outreach_store.init_schema()", "scheduler.run_forever"):
    if needle not in txt:
        problems += 1
        print(f"PROBLEM   app/main.py is missing: {needle}")
print()
print("All files look complete. Now run: python tests\\outreach_smoke.py" if not problems else f"{problems} problem(s). Re-copy the files marked above, then run this check again.")
sys.exit(1 if problems else 0)