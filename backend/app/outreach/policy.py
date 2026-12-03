"""Sending policy: ramp-up caps, send window, pause switch and the bounce brake."""
from datetime import datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator, model_validator

from . import countries, store

REQUIRED_PAUSE_NOTE = "Bounce rate is above your limit. Check list quality, then resume."


class RampStage(BaseModel):
    from_day: int = Field(ge=1)
    cap: int = Field(ge=1, le=500)


class OutreachSettings(BaseModel):
    timezone: str = "Asia/Karachi"
    window_start: int = Field(9, ge=0, le=23)
    window_end: int = Field(18, ge=1, le=24)
    weekdays_only: bool = True
    ramp: list[RampStage] = [
        RampStage(from_day=1, cap=20),
        RampStage(from_day=15, cap=40),
        RampStage(from_day=22, cap=100),
    ]
    min_gap_seconds: int = Field(60, ge=10, le=3600)
    max_gap_seconds: int = Field(180, ge=10, le=7200)
    blocked_countries: list[str] = ["DE", "AT", "CA"]
    bounce_brake_percent: float = Field(2.0, ge=0.5, le=20)
    bounce_brake_min_sent: int = Field(20, ge=5, le=500)
    paused: bool = False
    paused_reason: str = ""

    @field_validator("timezone")
    @classmethod
    def valid_tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"Unknown timezone: {v}")
        return v

    @field_validator("blocked_countries")
    @classmethod
    def valid_countries(cls, v: list[str]) -> list[str]:
        out = []
        for c in v:
            c = c.strip().upper()
            if c not in countries.ISO_SET:
                raise ValueError(f"Unknown country code: {c}")
            if c not in out:
                out.append(c)
        return out

    @model_validator(mode="after")
    def check(self):
        if self.window_start >= self.window_end:
            raise ValueError("Send window must end after it starts")
        if self.max_gap_seconds < self.min_gap_seconds:
            raise ValueError("Maximum gap must be at least the minimum gap")
        self.ramp = sorted(self.ramp, key=lambda s: s.from_day)
        if not self.ramp or self.ramp[0].from_day != 1:
            raise ValueError("The first ramp stage must start on day 1")
        return self


def get_settings() -> OutreachSettings:
    raw = store.kv_get("outreach_settings", {}) or {}
    try:
        return OutreachSettings(**raw)
    except Exception:  # noqa: BLE001 - corrupt settings fall back to safe defaults
        return OutreachSettings()


def save_settings(s: OutreachSettings) -> None:
    store.kv_set("outreach_settings", s.model_dump())


def _tz(s: OutreachSettings) -> ZoneInfo:
    return ZoneInfo(s.timezone)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def day_bounds_utc(now: datetime, s: OutreachSettings) -> tuple[str, str]:
    tz = _tz(s)
    local = now.astimezone(tz)
    start = datetime.combine(local.date(), time.min, tzinfo=tz)
    return iso(start), iso(start + timedelta(days=1))


def window_open(now: datetime, s: OutreachSettings) -> bool:
    local = now.astimezone(_tz(s))
    if s.weekdays_only and local.weekday() >= 5:
        return False
    return s.window_start <= local.hour < s.window_end


def ramp_day(now: datetime, s: OutreachSettings) -> int:
    first = store.first_sent_at()
    if not first:
        return 1
    tz = _tz(s)
    first_local = datetime.fromisoformat(first).astimezone(tz).date()
    return (now.astimezone(tz).date() - first_local).days + 1


def cap_for_day(day: int, s: OutreachSettings) -> int:
    cap = s.ramp[0].cap
    for stage in s.ramp:
        if stage.from_day <= day:
            cap = stage.cap
    return cap


def today_status(now: datetime | None = None, s: OutreachSettings | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    s = s or get_settings()
    start, end = day_bounds_utc(now, s)
    day = ramp_day(now, s)
    cap = cap_for_day(day, s)
    sent = store.sent_between(start, end)
    warnings: list[str] = []
    if cap >= 100:
        warnings.append("At 100 a day, consider a second mailbox to protect your domain's reputation.")
    return {
        "ramp_day": day,
        "cap": cap,
        "sent_today": sent,
        "remaining": max(cap - sent, 0),
        "window_open": window_open(now, s),
        "window": f"{s.window_start:02d}:00-{s.window_end:02d}:00 {s.timezone}" + (" (weekdays)" if s.weekdays_only else ""),
        "paused": s.paused,
        "paused_reason": s.paused_reason,
        "warnings": warnings,
    }


def check_bounce_brake(now: datetime | None = None) -> bool:
    """Pause sending if the recent bounce rate is above the limit. Returns True if it paused."""
    now = now or datetime.now(timezone.utc)
    s = get_settings()
    if s.paused:
        return False
    sent, bounced = store.sent_and_bounced_since(iso(now - timedelta(days=14)))
    if sent < s.bounce_brake_min_sent:
        return False
    rate = bounced / sent * 100
    if rate > s.bounce_brake_percent:
        s.paused = True
        s.paused_reason = (
            f"Bounce rate is {rate:.1f}% over the last 14 days (limit {s.bounce_brake_percent:g}%). "
            "Check list quality, then resume."
        )
        save_settings(s)
        return True
    return False