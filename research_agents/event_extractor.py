from __future__ import annotations

from datetime import date, datetime, timezone
import re

from .constants import DATE_PATTERNS, MONTH_PATTERN, YEAR_PATTERN, month_number
from .models import Article


# A four-digit token alone can be a serial number, distance, price, or citation.
_YEAR_PREFIX = re.compile(
    rf"\b(?:in|by|during|throughout|from|until|between|around|circa|"
    rf"early|late|the year|spring|summer|autumn|fall|winter|{MONTH_PATTERN})[,\s]+$"
    r"|\b(?:early|mid|late|year-end)[-–]$", re.I)
# Comparisons and relative references do not date the event being described.
_REFERENCE = re.compile(
    rf"\b(?:since|as in|compared (?:with|to)|before|after|last met in)\s+(?:(?:{MONTH_PATTERN})\s+)?$",
    re.I)
_COMPARISON = re.compile(
    r"\b(?:compared (?:with|to)|equivalent to|the (?:first|last|worst|largest|biggest) since|"
    r"same (?:way|form) as|after)\b[^,;.!?]{0,100}$", re.I)
_NOT_YEAR = re.compile(
    r"^(?:[./-]\d|[,.]\d|\s*(?:%|°|[ap]\.?m\.?\b|UTC\b|GMT\b|B\.?C\.?(?:E\.?)?\b)|"
    r"\s+(?:km|m|ft|miles?|meters?|metres?|feet|kg|hours?|seconds?|days?|years?|"
    r"people|persons?|cases?|units?|dollars?|million|billion|votes?|workers?|troops?|"
    r"students?|residents?|participants?|employees?|deaths?|pages?|copies)\b)", re.I)
_METADATA = re.compile(
    r"^(?:(?:last\s+)?(?:updated|published|posted|retrieved|accessed|archived|copyright)\b|©)"
    r"|https?://|\b(?:click here|subscribe now|all rights reserved)\b", re.I)
_PLANNED = re.compile(r"\b(?:scheduled|expected|projected|planned|aiming|slated) (?:to|for)\b", re.I)
_SENTENCE_END = re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9"“\[])|(?<=[a-z0-9]\.)(?=[A-Z][a-z])')
_ABBREV = re.compile(rf"(?:\b(?:{MONTH_PATTERN})|\b(?:[A-Z]\.){{2,}}|\b(?:Dr|Mr|Mrs|Ms|No)\.)$", re.I)


def _sentences(paragraph: str):
    start = 0
    for boundary in _SENTENCE_END.finditer(paragraph):
        if not _ABBREV.search(paragraph[max(start, boundary.start() - 14):boundary.start()]):
            yield paragraph[start:boundary.start()].strip()
            start = boundary.end()
    yield paragraph[start:].strip()


def _full_date(kind: int, match: re.Match) -> date | None:
    first, second, third = match.groups()
    if kind == 0:
        return date(int(third), month_number(first), int(second))
    if kind == 1:
        return date(int(third), month_number(second), int(first))
    if kind == 2:
        return date(int(first), int(second), int(third))
    a, b = int(first), int(second)
    if a != b and a <= 12 and b <= 12:
        return None  # The source could be using either D/M or M/D.
    month, day = (b, a) if a > 12 else (a, b)
    return date(int(third), month, day)


class EventExtractor:
    """Extract dates supported by the sentence itself, never by article-wide frequency."""

    @staticmethod
    def _event_dates(sentence: str) -> list[tuple[str, str, str]]:
        today = datetime.now(timezone.utc).date()
        days = set()
        has_full_date = False
        for kind, pattern in enumerate(DATE_PATTERNS):
            for match in pattern.finditer(sentence):
                # Invalid or ambiguous full dates must not fall through to a year-only event.
                has_full_date = True
                if _REFERENCE.search(sentence[:match.start()]):
                    continue
                try:
                    parsed = _full_date(kind, match)
                except ValueError:
                    continue
                if (parsed and 1000 <= parsed.year and parsed <= today
                        and not re.match(r"\s*B\.?C\.?(?:E\.?)?\b", sentence[match.end():], re.I)):
                    days.add(parsed.isoformat())
        if has_full_date:
            return [(value, "day", "explicit full date") for value in sorted(days)]

        years = set()
        for match in YEAR_PATTERN.finditer(sentence):
            value = match.group()
            before, after = sentence[:match.start()], sentence[match.end():]
            if (int(value) > today.year or _NOT_YEAR.match(after) or _REFERENCE.search(before)
                    or _COMPARISON.search(before[-140:])):
                continue
            if _YEAR_PREFIX.search(before) or (not before and re.match(r"\s*[:–—-]\s+\D", after)):
                years.add(value)
        return [(value, "year", "explicit year only") for value in sorted(years)]

    def extract(self, article: Article) -> list[dict]:
        if article.fetch_status != "ok":
            return []
        events = []
        for paragraph in article.paragraphs:
            previous = ""
            for sentence in _sentences(paragraph):
                if (not 14 <= len(sentence) <= 1200 or _METADATA.search(sentence)
                        or _PLANNED.search(sentence)):
                    previous = ""
                    continue
                dates = self._event_dates(sentence)
                # Keep one preceding undated sentence for anaphora, never another date's passage.
                context = f"{previous} {sentence}".strip()
                previous = "" if dates or YEAR_PATTERN.search(sentence) else sentence
                for event_date, precision, basis in dates:
                    events.append({
                        "event_date": event_date,
                        "date_precision": precision,
                        "event": sentence,
                        "context": context,
                        "evidence": sentence,
                        "source_title": article.title,
                        "publisher": article.publisher,
                        "source_url": article.url,
                        "source_kind": article.source_kind,
                        "reference_page": article.reference_page,
                        "article_published_at": article.published_at,
                        "date_basis": basis,
                    })
        return events
