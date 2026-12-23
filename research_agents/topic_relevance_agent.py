from __future__ import annotations
from difflib import SequenceMatcher
import re
from urllib.parse import unquote, urlsplit
from .research_planner_agent import ResearchPlannerAgent

class TopicRelevanceAgent:
    """Rejects pages and event claims that do not actually discuss the requested topic."""

    STOP_WORDS = {"the", "and", "for", "from", "with", "about", "what", "when", "where", "who", "how", "was", "were", "its", "that", "this", "into", "near", "has", "had", "have", "on", "in", "of", "to", "a", "an"}
    GENERIC_TERMS = {"war", "conflict", "history", "timeline", "chronology", "event", "events", "crisis", "story", "overview", "key", "major", "causes", "consequences"}

    def __init__(self, topic: str):
        self.context = ResearchPlannerAgent.context_for(topic)
        self.topic_terms = {word.casefold() for word in re.findall(r"[A-Za-z0-9]+", self.context["normalized_topic"])
                            if word.casefold() not in self.STOP_WORDS | self.GENERIC_TERMS and (len(word) > 1 or word.isdigit())}

    @staticmethod
    def _tokens(text: str) -> set[str]:
        return {word.casefold() for word in re.findall(r"[A-Za-z0-9]+", text)}

    def match_count(self, text: str) -> int:
        words = self._tokens(text)
        matched = 0
        for term in self.topic_terms:
            if term in words or any(len(word) >= 5 and SequenceMatcher(None, term, word).ratio() >= 0.80 for word in words):
                matched += 1
        return matched

    def is_relevant_text(self, text: str) -> bool:
        if not self.topic_terms:
            return False
        # Body text often uses a short name, pronouns, or a related wording;
        # source selection separately requires a stronger topic match.
        return self.match_count(text) >= 1

    def is_relevant_event(self, event: dict) -> bool:
        """A date, a number or one generic word alone cannot identify a multiword subject."""
        words = self._tokens(event["context"])
        terms = self.topic_terms
        if not terms:
            return False
        if len(terms) == 1:
            return self.is_relevant_text(event["context"])
        names = {word for word in terms if not word.isdigit()}
        numbers = terms - names
        if numbers:
            # Reject references to another numbered subject, even on a page
            # devoted to the requested one. A calendar day is not a name.
            tokens = re.findall(r"[a-z0-9]+", event.get("event", event["context"]).casefold())
            mentioned = {b for a, b in zip(tokens, tokens[1:]) if a in names and b.isdigit()}
            if mentioned:
                return bool(mentioned & numbers)
        # A dedicated encyclopedia page supplies the subject for sentences
        # that use pronouns or identify only the participants.
        if event.get("source_kind") == "Wikipedia article":
            path = unquote(urlsplit(event["source_url"]).path.rsplit("/", 1)[-1])
            title = self._tokens(path) - self.STOP_WORDS - self.GENERIC_TERMS
            if title == terms and (event.get("date_precision") == "day" or names & words):
                return True
        if len(names & words) >= 2:
            return True
        if names & words and any(len(n) == 4 and n in words for n in numbers):
            return True
        ordered = [w for w in re.findall(r"[a-z0-9]+", self.context["normalized_topic"].casefold()) if w in names]
        if len(ordered) >= 3:
            initials = "".join(w[0] for w in ordered)
            if any(initials[:n] in words for n in range(3, len(initials) + 1)):
                return True
        return False

    def is_relevant(self, text: str, reference_page_title: str = "") -> bool:
        return self.is_relevant_text(f"{text} {reference_page_title}")

