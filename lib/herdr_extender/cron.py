"""Five-field cron expressions in local time."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

FIELDS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
MONTHS = {name: n for n, name in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
WEEKDAYS = {name: n for n, name in enumerate("sun mon tue wed thu fri sat".split())}


def _field(text, low, high):
    values = set()
    for part in text.split(","):
        body, slash, step_text = part.partition("/")
        step = int(step_text) if slash else 1
        if step < 1:
            raise ValueError(f"bad step: {part}")
        if body == "*":
            start, end = low, high
        elif "-" in body:
            a, b = body.split("-", 1)
            start, end = int(a), int(b)
        else:
            start = int(body)
            end = high if slash else start
        if not low <= start <= end <= high:
            raise ValueError(f"out of range: {part}")
        values.update(range(start, end + 1, step))
    return frozenset(values)


@dataclass(frozen=True)
class Cron:
    minutes: frozenset
    hours: frozenset
    days: frozenset
    months: frozenset
    weekdays: frozenset
    any_day: bool
    any_weekday: bool

    def matches_day(self, when):
        if when.month not in self.months:
            return False
        day = when.day in self.days
        weekday = when.isoweekday() % 7 in self.weekdays
        # Standard cron: when both are restricted, either one is enough.
        if self.any_day or self.any_weekday:
            return day and weekday
        return day or weekday

    def matches(self, when):
        return when.minute in self.minutes and when.hour in self.hours and self.matches_day(when)

    def next_after(self, when):
        start = when.replace(second=0, microsecond=0) + timedelta(minutes=1)
        midnight = start.replace(hour=0, minute=0)
        # Eight years reaches the next 29 February across a skipped leap year.
        for offset in range(366 * 8):
            day = midnight + timedelta(days=offset)
            if not self.matches_day(day):
                continue
            for hour in sorted(self.hours):
                for minute in sorted(self.minutes):
                    found = day.replace(hour=hour, minute=minute)
                    if found >= start:
                        return found
        return None


def parse(expression):
    parts = str(expression).split()
    if len(parts) != 5:
        raise ValueError("expected five fields")
    for at, names in ((3, MONTHS), (4, WEEKDAYS)):
        parts[at] = re.sub("[A-Za-z]+", lambda word: str(names.get(word[0].lower(), word[0])), parts[at])
    minutes, hours, days, months, weekdays = (
        _field(part, low, high) for part, (low, high) in zip(parts, FIELDS)
    )
    return Cron(
        minutes, hours, days, months,
        frozenset(day % 7 for day in weekdays),
        parts[2].startswith("*"), parts[4].startswith("*"),
    )


def describe(expression):
    """The preset an expression stands for, so screens can put it in words."""
    custom = {"kind": "custom", "hour": None, "minute": None, "day": None}
    parts = str(expression).split()
    if len(parts) != 5 or not parts[0].isdigit() or parts[2:4] != ["*", "*"]:
        return custom
    minute, hour, weekday = int(parts[0]), parts[1], parts[4]
    if hour == "*" and weekday == "*":
        return {**custom, "kind": "hourly", "minute": minute}
    if not hour.isdigit():
        return custom
    found = {**custom, "hour": int(hour), "minute": minute}
    if weekday == "*":
        return {**found, "kind": "daily"}
    if weekday == "1-5":
        return {**found, "kind": "weekdays"}
    if weekday.isdigit():
        return {**found, "kind": "weekly", "day": int(weekday) % 7}
    return custom


def now():
    return datetime.now()
