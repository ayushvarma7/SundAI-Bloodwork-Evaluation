"""Resolve time expressions against a document's authored date, keeping precision honest (Phase 4).

A TimeWindow is [start, end). For point facts it is the window the point fell in; for states, start is
the valid_from and end is the valid_to (None = ongoing).
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from accum.models import TimePrecision, utc

_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
_MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
_NUM_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
              "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "couple of": 2, "few": 3}


@dataclass(frozen=True)
class TimeWindow:
    start: datetime | None
    end: datetime | None
    precision: TimePrecision


def _dt(y: int, m: int = 1, d: int = 1) -> datetime:
    return datetime(y, m, d, tzinfo=timezone.utc)


def _add_months(dt: datetime, months: int) -> datetime:
    y, m = divmod(dt.month - 1 + months, 12)
    y += dt.year
    m += 1
    d = min(dt.day, calendar.monthrange(y, m)[1])
    return dt.replace(year=y, month=m, day=d)


def _month_start(dt: datetime) -> datetime:
    return _dt(dt.year, dt.month, 1)


def _day(dt: datetime) -> datetime:
    return _dt(dt.year, dt.month, dt.day)


def _num(s: str) -> int | None:
    s = s.strip().lower()
    if s.isdigit():
        return int(s)
    return _NUM_WORDS.get(s)


def resolve(expr: str | None, ref: datetime | date | None, dob: datetime | date | None = None) -> TimeWindow | None:
    """Resolve one expression. Returns None when the expression is not understood."""
    if not expr:
        return None
    ref = utc(ref)
    dob = utc(dob)
    e = expr.strip().lower().rstrip(".")
    e = re.sub(r"\s+", " ", e)

    # ISO date / partial ISO
    m = re.fullmatch(r"(?:on |dated |drawn )?(\d{4})-(\d{2})-(\d{2})", e)
    if m:
        d = _dt(int(m[1]), int(m[2]), int(m[3]))
        return TimeWindow(d, d + timedelta(days=1), TimePrecision.DAY)
    m = re.fullmatch(r"(?:in )?(\d{4})-(\d{2})", e)
    if m:
        d = _dt(int(m[1]), int(m[2]))
        return TimeWindow(d, _add_months(d, 1), TimePrecision.MONTH)
    # "march 2024", "in june 2019"
    m = re.fullmatch(r"(?:in |since |from )?([a-z]+)\.? (\d{4})", e)
    if m and m[1] in _MONTHS:
        d = _dt(int(m[2]), _MONTHS[m[1]])
        if e.startswith(("since", "from")):
            return TimeWindow(d, None, TimePrecision.MONTH)
        return TimeWindow(d, _add_months(d, 1), TimePrecision.MONTH)
    # "in 2019", "2019", "since 2019", "until 2019"
    m = re.fullmatch(r"(in |during |since |from |until |till |up to )?(\d{4})", e)
    if m:
        y = int(m[2])
        if m[1] and m[1].strip() in ("since", "from"):
            return TimeWindow(_dt(y), None, TimePrecision.YEAR)
        if m[1] and m[1].strip() in ("until", "till", "up to"):
            return TimeWindow(None, _dt(y + 1), TimePrecision.YEAR)
        return TimeWindow(_dt(y), _dt(y + 1), TimePrecision.YEAR)
    # "at age 20", "from age 20"
    m = re.fullmatch(r"(?:at |from |since )?(?:the )?age (?:of )?(\d{1,3})", e)
    if m:
        if dob is None:
            return None
        start = dob.replace(year=dob.year + int(m[1]))
        return TimeWindow(_day(start), _day(start.replace(year=start.year + 1)), TimePrecision.YEAR)

    if ref is None:
        return None

    # "since march" (month name, no year): most recent such month on/before ref
    m = re.fullmatch(r"(?:since|from) ([a-z]+)", e)
    if m and m[1] in _MONTHS:
        mo = _MONTHS[m[1]]
        y = ref.year if mo <= ref.month else ref.year - 1
        return TimeWindow(_dt(y, mo), None, TimePrecision.MONTH)
    m = re.fullmatch(r"(?:in|last) ([a-z]+)", e)
    if m and m[1] in _MONTHS:
        mo = _MONTHS[m[1]]
        y = ref.year if mo < ref.month or (e.startswith("in") and mo <= ref.month) else ref.year - 1
        d = _dt(y, mo)
        return TimeWindow(d, _add_months(d, 1), TimePrecision.MONTH)

    today = _day(ref)
    if e in ("today", "this morning", "this afternoon", "same day", "the same day", "now", "currently", "at this visit",
             "on the day of the visit"):
        return TimeWindow(today, today + timedelta(days=1), TimePrecision.DAY)
    if e in ("yesterday", "last night"):
        return TimeWindow(today - timedelta(days=1), today, TimePrecision.DAY)
    if e in ("over the weekend", "this weekend", "last weekend", "on the weekend"):
        return TimeWindow(today - timedelta(days=7), today + timedelta(days=1), TimePrecision.APPROXIMATE)
    if e in ("last week", "this week", "past week", "in the past week", "over the past week"):
        return TimeWindow(today - timedelta(days=7), today + timedelta(days=1), TimePrecision.APPROXIMATE)
    if e in ("recently", "lately"):
        return TimeWindow(today - timedelta(days=90), today + timedelta(days=1), TimePrecision.APPROXIMATE)
    if e in ("last year", "in the last year", "past year", "in the past year", "over the past year"):
        return TimeWindow(_add_months(today, -12), today, TimePrecision.APPROXIMATE)
    if re.fullmatch(r"(?:a )?(?:few|several|couple of|couple) years ago", e):
        return TimeWindow(_add_months(today, -12 * 5), _add_months(today, -12 * 2), TimePrecision.APPROXIMATE)
    if re.fullmatch(r"(?:many|several) years ago|years ago|in the past|previously|in childhood|as a child", e):
        return TimeWindow(None, today, TimePrecision.APPROXIMATE)

    # "past 12 months", "in the last 6 months", "over the past 2 years", "the last 30 days"
    m = re.fullmatch(r"(?:in |over |during )?(?:the )?(?:past|last|previous) (\w+(?: of)?) (day|week|month|year)s?", e)
    if m:
        n = _num(m[1])
        if n is not None:
            start = {"day": lambda: today - timedelta(days=n), "week": lambda: today - timedelta(weeks=n),
                     "month": lambda: _add_months(today, -n), "year": lambda: _add_months(today, -12 * n)}[m[2]]()
            return TimeWindow(start, today, TimePrecision.APPROXIMATE)

    # "3 days ago", "two months ago", "a year ago"
    m = re.fullmatch(r"(?:about |around |approximately |roughly )?(\w+(?: of)?) (day|week|month|year)s? ago", e)
    if m:
        n = _num(m[1])
        if n is not None:
            approx = e.startswith(("about", "around", "approximately", "roughly")) or m[1] in ("few", "couple of")
            if m[2] == "day":
                d = today - timedelta(days=n)
                return TimeWindow(d, d + timedelta(days=1), TimePrecision.APPROXIMATE if approx else TimePrecision.DAY)
            if m[2] == "week":
                d = today - timedelta(weeks=n)
                return TimeWindow(d - timedelta(days=3), d + timedelta(days=4), TimePrecision.APPROXIMATE)
            if m[2] == "month":
                d = _month_start(_add_months(today, -n))
                return TimeWindow(d, _add_months(d, 1), TimePrecision.APPROXIMATE if approx else TimePrecision.MONTH)
            d = _add_months(today, -12 * n)
            return TimeWindow(_add_months(d, -6), _add_months(d, 6), TimePrecision.APPROXIMATE)
    return None


def window_for_document(authored_at: datetime | None, precision: TimePrecision) -> TimeWindow:
    """The default window when a fact carries no time expression: the document's own date."""
    if authored_at is None:
        return TimeWindow(None, None, TimePrecision.APPROXIMATE)
    d = _day(authored_at)
    if precision in (TimePrecision.DAY, TimePrecision.EXACT):
        return TimeWindow(d, d + timedelta(days=1), TimePrecision.DAY)
    return TimeWindow(d, None, precision)
