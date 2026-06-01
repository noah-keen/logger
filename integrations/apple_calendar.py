"""
.ics / iCalendar importer.

Handles files exported from:
  - Apple Calendar (File → Export → Export…)
  - Outlook (File → Save Calendar)
  - Google Calendar (Settings → Export)

Recurring events are expanded from the earliest known date up to
today + 365 days, capped at 2 000 occurrences per rule so a daily
birthday reminder doesn't generate 50 000 rows.
"""
import os
from datetime import date, datetime, timedelta

from icalendar import Calendar, vDatetime, vDate
from dateutil.rrule import rrulestr
from dateutil import tz

from .base import BaseImporter, Event


# Scan recurrences from this far back in history
_HISTORY_YEARS = 20
# Expand recurrences this far into the future
_FUTURE_DAYS   = 365
# Safety cap per RRULE
_MAX_OCC       = 2_000


def _to_local_date(dt_val) -> tuple:
    """
    Given a DTSTART/DTEND value, return (date_obj, time_str_or_None).
    time_str is 'HH:MM' for timed events, None for all-day events.
    """
    if isinstance(dt_val, datetime):
        # Bring timezone-aware datetimes to local wall clock
        if dt_val.tzinfo is not None:
            dt_val = dt_val.astimezone(tz.tzlocal()).replace(tzinfo=None)
        return dt_val.date(), dt_val.strftime('%H:%M')
    else:
        # plain date → all-day
        return dt_val, None


class ICSImporter(BaseImporter):
    source_name = 'apple_calendar'

    def can_handle(self, filepath: str) -> bool:
        return filepath.lower().endswith('.ics')

    def run(self, filepath: str) -> list:
        with open(filepath, 'rb') as fh:
            cal = Calendar.from_ical(fh.read())

        cal_name = str(cal.get('X-WR-CALNAME', os.path.splitext(os.path.basename(filepath))[0]))

        today     = date.today()
        horizon   = today + timedelta(days=_FUTURE_DAYS)
        past_gate = today.replace(year=max(today.year - _HISTORY_YEARS, 1900))

        events: list[Event] = []

        for component in cal.walk():
            if component.name != 'VEVENT':
                continue

            summary     = str(component.get('SUMMARY', '')).strip() or '(No title)'
            description = str(component.get('DESCRIPTION', '')).strip() or None
            location    = str(component.get('LOCATION', '')).strip()  or None
            uid         = str(component.get('UID', ''))

            dtstart_prop = component.get('DTSTART')
            dtend_prop   = component.get('DTEND') or component.get('DUE')

            if dtstart_prop is None:
                continue

            start_date, start_time = _to_local_date(dtstart_prop.dt)
            all_day = (start_time is None)

            if dtend_prop is not None:
                end_date_raw, end_time = _to_local_date(dtend_prop.dt)
                # iCal all-day DTEND is exclusive (the day *after* the last day)
                if all_day and end_date_raw > start_date:
                    end_date = end_date_raw - timedelta(days=1)
                else:
                    end_date = end_date_raw
            else:
                end_date  = start_date
                end_time  = None

            metadata: dict = {'calendar': cal_name}
            if location:
                metadata['location'] = location

            rrule_prop = component.get('RRULE')

            if rrule_prop:
                # Build an rrulestr the dateutil way
                try:
                    # We need a datetime for rrulestr even for all-day events
                    if all_day:
                        dtstart_dt = datetime(start_date.year, start_date.month, start_date.day)
                    else:
                        dtstart_dt = datetime.combine(start_date, datetime.min.time())
                        if dtstart_prop.dt.tzinfo:
                            # already converted to local above, but rrule needs naive
                            pass

                    rrule_text = 'RRULE:' + rrule_prop.to_ical().decode()
                    rule = rrulestr(rrule_text, dtstart=dtstart_dt, ignoretz=True)

                    scan_start = datetime(past_gate.year, past_gate.month, past_gate.day)
                    scan_end   = datetime(horizon.year,   horizon.month,   horizon.day)

                    occurrences = list(rule.between(scan_start, scan_end, inc=True))[:_MAX_OCC]

                    # Also handle EXDATEs (cancelled occurrences)
                    exdate_prop = component.get('EXDATE')
                    excluded: set[date] = set()
                    if exdate_prop:
                        exdates = exdate_prop if isinstance(exdate_prop, list) else [exdate_prop]
                        for exd in exdates:
                            for exdt in (exd.dts if hasattr(exd, 'dts') else [exd]):
                                try:
                                    excluded.add(_to_local_date(exdt.dt)[0])
                                except Exception:
                                    pass

                    for occ in occurrences:
                        occ_date = occ.date() if isinstance(occ, datetime) else occ
                        if occ_date in excluded:
                            continue
                        events.append(Event(
                            date       = occ_date.isoformat(),
                            source     = self.source_name,
                            event_type = 'calendar_event',
                            title      = summary,
                            description= description,
                            start_time = None if all_day else start_time,
                            end_time   = None if all_day else end_time,
                            metadata   = metadata,
                        ))
                except Exception:
                    # If rrule parsing fails entirely, fall through and add as a
                    # single-occurrence event on the original start date
                    if past_gate <= start_date <= horizon:
                        events.append(Event(
                            date       = start_date.isoformat(),
                            source     = self.source_name,
                            event_type = 'calendar_event',
                            title      = summary,
                            description= description,
                            start_time = None if all_day else start_time,
                            end_time   = None if all_day else end_time,
                            metadata   = metadata,
                        ))
            else:
                # Non-recurring: emit one event per day it spans (capped at 30
                # so a two-week vacation doesn't flood every day with duplicates)
                current = max(start_date, past_gate)
                last    = min(end_date, horizon)
                span_cap = 30
                day_count = 0
                while current <= last and day_count < span_cap:
                    events.append(Event(
                        date       = current.isoformat(),
                        source     = self.source_name,
                        event_type = 'calendar_event',
                        title      = summary,
                        description= description,
                        start_time = None if all_day else start_time,
                        end_time   = None if all_day else end_time,
                        metadata   = metadata,
                    ))
                    current   += timedelta(days=1)
                    day_count += 1

        return events
