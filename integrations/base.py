"""
Base classes for Logger integrations.

Each integration implements a BaseImporter subclass that converts a local
file into a list of Event objects.  Events are stored in the `events` table
and are completely separate from the user's manual `entries`.
"""
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Event:
    date: str                              # YYYY-MM-DD
    source: str                            # 'apple_calendar', etc.
    event_type: str                        # 'calendar_event', 'transaction', …
    title: str
    description: Optional[str] = None
    start_time: Optional[str] = None       # 'HH:MM' for timed events; None = all-day
    end_time: Optional[str] = None         # 'HH:MM' or None
    metadata: dict = field(default_factory=dict)   # source-specific extras


class BaseImporter:
    source_name: str = ''

    def can_handle(self, filepath: str) -> bool:
        """Return True if this importer knows how to handle the given file."""
        raise NotImplementedError

    def run(self, filepath: str) -> list:
        """Parse the file and return a list of Event objects."""
        raise NotImplementedError
