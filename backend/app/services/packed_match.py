"""A match as JSON (what the database keeps of it, `saved_matches`), and a finished match kept small in memory."""

from __future__ import annotations

import zlib
from dataclasses import dataclass, fields
from datetime import datetime
from typing import TypedDict, get_type_hints

from pydantic import TypeAdapter

from app.schemas.match_schema import MatchStatus, MatchSummary
from app.services.managed_match import ManagedMatch

_TYPES = get_type_hints(ManagedMatch)
# all but `fed_at`: a reading of this process's clock says nothing to the next one
_FIELDS = tuple(f.name for f in fields(ManagedMatch) if f.init and f.name != "fed_at")
# total=False: a match written before a field was added gets that field's default
_JSON = TypeAdapter(TypedDict("_MatchJson", {name: _TYPES[name] for name in _FIELDS}, total=False))  # type: ignore[operator, misc]


def match_to_json(match: ManagedMatch) -> str:
    # the models' defaults (a statistic the feed does not send) are left out: half the size, here and once read back
    return _JSON.dump_json({name: getattr(match, name) for name in _FIELDS}, exclude_defaults=True).decode("utf-8")


def match_from_json(body: str | bytes) -> ManagedMatch:
    """The match as it was written. Raises ValueError when `body` is not one."""
    return ManagedMatch(**_JSON.validate_json(body))


@dataclass(frozen=True)
class PackedMatch:
    """A finished match as the list shows it, the rest compressed until it is opened: about 13 KB, where one followed
    live takes over 200 KB, so a list that keeps every old match fits the server's memory."""

    summary: MatchSummary
    provider: str
    provider_match_id: str
    identity: frozenset[tuple[str, str]]
    kickoff: datetime | None
    body: bytes

    @classmethod
    def of(cls, body: str) -> PackedMatch:
        m = match_from_json(body)
        return cls(m.to_summary(), m.provider, m.provider_match_id, m.identity, m.kickoff, zlib.compress(body.encode("utf-8")))

    @property
    def match_id(self) -> str:
        return self.summary.match_id

    @property
    def status(self) -> MatchStatus:
        return self.summary.status

    def to_summary(self) -> MatchSummary:
        return self.summary

    def open(self) -> ManagedMatch:
        return match_from_json(zlib.decompress(self.body))
