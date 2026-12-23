from __future__ import annotations
import re

from .constants import DATE_PATTERNS, YEAR_PATTERN


class EventConflictReviewerAgent:
    """Compare the actual claims, not all events that share a topic word."""

    @staticmethod
    def _signature(event: dict) -> str:
        text = re.sub(r"\[\s*\d+\s*\]", "", event["event"].casefold())
        for pattern in DATE_PATTERNS:
            text = pattern.sub(" DATE ", text)
        if event["date_precision"] == "year":
            text = YEAR_PATTERN.sub(" DATE ", text)
        return " ".join(re.findall(r"\w+", text))

    def review(self, events: list[dict], topic: str) -> tuple[list[dict], list[dict]]:
        groups: dict[str, list[dict]] = {}
        for event in events:
            signature = self._signature(event)
            if signature.split().count("DATE") == 1:
                groups.setdefault(signature, []).append(event)
        conflicts = set()
        for group in groups.values():
            dates = sorted({event["event_date"] for event in group})
            if len({event["source_url"] for event in group}) < 2:
                continue
            # A year and a full date in that same year are compatible.
            if len({value[:4] for value in dates}) == 1 and sum(len(v) > 4 for v in dates) <= 1:
                continue
            conflicts.update(dates)
            for event in group:
                event["date_conflict"] = dates
                event["date_conflict_review"] = "Similar claims cite different dates. Check the sources."
        return events, sorted(conflicts)
