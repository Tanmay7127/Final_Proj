"""Rental windows use local India time; daily bookings include both dates."""
from datetime import date, time
from math import ceil

SECONDS_PER_DAY = 86400


def window(start: date, end: date, start_time: time | None = None,
           end_time: time | None = None) -> tuple[int, int]:
    """Return a half-open interval on a timezone-independent local timeline."""
    def point(day, clock):
        return day.toordinal() * SECONDS_PER_DAY + clock.hour * 3600 + clock.minute * 60 + clock.second

    if start_time is None and end_time is None:
        if end < start:
            raise ValueError("End date must be on or after start date.")
        return point(start, time.min), point(end, time.min) + SECONDS_PER_DAY
    if start_time is None or end_time is None:
        raise ValueError("Both start and end times are required.")
    if any(t.tzinfo is not None or t.second or t.microsecond for t in (start_time, end_time)):
        raise ValueError("Use local India time with minute precision.")
    first, last = point(start, start_time), point(end, end_time)
    if last <= first:
        raise ValueError("End date and time must be after start date and time.")
    return first, last


def billing_duration(unit, start, end, start_time=None, end_time=None):
    if unit == "HOUR" and (start_time is None or end_time is None):
        raise ValueError("Hourly rentals require start and end times.")
    if unit == "DAY" and (start_time is not None or end_time is not None):
        raise ValueError("Daily rentals use dates only.")
    first, last = window(start, end, start_time, end_time)
    return ceil((last - first) / (3600 if unit == "HOUR" else SECONDS_PER_DAY))


def peak_reserved(requested, reservations):
    """Peak simultaneous quantity, not the sum across non-overlapping slots."""
    events = {}
    for first, last, quantity in reservations:
        first, last = max(first, requested[0]), min(last, requested[1])
        if first < last:
            events[first] = events.get(first, 0) + quantity
            events[last] = events.get(last, 0) - quantity
    running = peak = 0
    for point in sorted(events):
        running += events[point]
        peak = max(peak, running)
    return peak
