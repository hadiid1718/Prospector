"""Background sender: paces approved emails inside the daily cap and send window."""
import logging
import random
import threading
import time
from datetime import datetime, timedelta, timezone

from . import compose, gmail, policy, store

log = logging.getLogger("prospector.scheduler")
RETRY_AFTER = timedelta(minutes=5)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def tick(now: datetime | None = None) -> str:
    """Send at most one email. Returns a short reason code (also used by tests)."""
    now = now or datetime.now(timezone.utc)
    s = policy.get_settings()
    if s.paused:
        return "paused"
    if not gmail.connected():
        return "gmail_not_connected"
    wait_until = store.kv_get("next_send_not_before")
    if wait_until and _iso(now) < wait_until:
        return "waiting"
    if not policy.window_open(now, s):
        return "outside_window"
    status = policy.today_status(now, s)
    if status["sent_today"] >= status["cap"]:
        return "cap_reached"
    row = store.claim_next_approved(_iso(now))
    if not row:
        return "idle"
    return _send(row, s, now)


def _send(row: dict, s: policy.OutreachSettings, now: datetime) -> str:
    eid = row["id"]
    if store.is_suppressed(row["to_email"]):
        store.update_email(eid, status="skipped", note="Suppressed before sending")
        return "suppressed"
    try:
        msg = compose.build_message(row, store.get_sender(), gmail.connected_email())
        res = gmail.send(msg)
    except gmail.GmailTransient as e:
        store.update_email(eid, status="approved", send_after=_iso(now + RETRY_AFTER), note=str(e)[:200])
        store.kv_set("next_send_not_before", _iso(now + RETRY_AFTER))
        return "transient_error"
    except gmail.GmailAuthError as e:
        store.update_email(eid, status="approved", note=str(e)[:200])
        store.kv_set("gmail_error", str(e)[:200])
        store.kv_set("next_send_not_before", _iso(now + RETRY_AFTER))
        return "auth_error"
    except gmail.GmailError as e:
        store.update_email(eid, status="failed", note=str(e)[:300])
        return "failed"
    store.update_email(eid, status="sent", sent_at=_iso(now), note="",
                       gmail_message_id=res.get("id", ""), gmail_thread_id=res.get("threadId", ""))
    store.log_event(eid, "sent")
    gap = random.randint(s.min_gap_seconds, s.max_gap_seconds)
    store.kv_set("next_send_not_before", _iso(now + timedelta(seconds=gap)))
    policy.check_bounce_brake(now)
    return "sent"


def check_bounces() -> int:
    """Mark sent emails as bounced when Gmail received a delivery-failure notice in their thread."""
    if not gmail.connected():
        return 0
    marked = 0
    for thread_id in gmail.list_failure_threads():
        for e in store.emails_by_thread(thread_id):
            if e["status"] == "sent":
                store.update_email(e["id"], status="bounced")
                store.suppress(e["to_email"], "bounced", e["id"])
                store.cancel_unsent_for(e["to_email"], "Address bounced")
                store.log_event(e["id"], "bounced")
                marked += 1
    if marked:
        policy.check_bounce_brake()
    return marked


def run_forever(stop: threading.Event) -> None:
    last_bounce_check = 0.0
    while not stop.is_set():
        try:
            tick()
            if time.time() - last_bounce_check > 300:
                last_bounce_check = time.time()
                check_bounces()
        except Exception:  # noqa: BLE001 - the loop must survive any single failure
            log.exception("Scheduler tick failed")
        stop.wait(20)