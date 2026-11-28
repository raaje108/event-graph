from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from typing import Iterable
from urllib.parse import urlparse

from .research_planner_agent import ResearchPlannerAgent
from .news_search_agent import NewsSearchAgent
from .wikipedia_reference_agent import WikipediaReferenceAgent
from .source_quality_agent import SourceQualityAgent

class SourceResearchOrchestratorAgent:
    """Plans delegated searches, runs agents concurrently, then reviews their sources."""

    def __init__(self):
        self.planner = ResearchPlannerAgent()
        self.search_agent = NewsSearchAgent()
        self.wikipedia_agent = WikipediaReferenceAgent()
        self.quality_agent = SourceQualityAgent()

    def research(self, topic: str, limit: int, extra_domains: Iterable[str] = ()) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
        jobs = self.planner.plan(topic)
        with ThreadPoolExecutor(max_workers=min(8, len(jobs) + 1)) as pool:
            search_future = pool.map(self.search_agent.search, jobs)
            wiki_future = pool.submit(self.wikipedia_agent.discover, topic, max(limit, 10))
            batches = list(search_future)
            wiki_batch = wiki_future.result()
        reserve = min(max(1, limit // 3), max(0, limit - 1))
        wiki_sources = self.quality_agent.select([wiki_batch], reserve, extra_domains, topic) if reserve else []
        search_sources = self.quality_agent.select(batches, limit - len(wiki_sources), extra_domains, topic)
        sources = search_sources + wiki_sources
        if len(sources) < limit:
            used = {source["url"] for source in sources}
            additional_wikipedia = self.quality_agent.select([wiki_batch], limit, extra_domains, topic)
            sources.extend(source for source in additional_wikipedia
                           if source["url"] not in used and len(sources) < limit)
        if len(sources) < limit:
            used = {source["url"] for source in sources}
            additional = self.quality_agent.select(batches, limit, extra_domains, topic)
            sources.extend(source for source in additional if source["url"] not in used and len(sources) < limit)
        run_trace = [{"provider": batch["job"]["provider"], "query": batch["job"]["query"],
                      "candidate_count": len(batch["candidates"]), "error": batch["error"]}
                     for batch in batches]
        run_trace.append({"provider": "wikipedia", "query": topic,
                          "candidate_count": len(wiki_batch["candidates"]), "error": wiki_batch["error"]})
        # Keep a visible fallback trail even when source-quality selection
        # rejects every candidate. These are discovery leads, never treated as
        # verified event evidence by the timeline extractor.
        leads = []
        seen_leads = set()
        for batch in [*batches, wiki_batch]:
            for candidate in batch.get("candidates", []):
                url = candidate.get("url", "").strip()
                title = " ".join(candidate.get("title", "").split())
                if urlparse(url).scheme not in {"http", "https"}:
                    continue
                key = (url, title.casefold())
                if not url or not title or key in seen_leads:
                    continue
                seen_leads.add(key)
                leads.append({
                    "title": title,
                    "url": url,
                    "publisher": candidate.get("publisher", "Publisher not identified"),
                    "published_at": candidate.get("published_at", ""),
                    "summary": " ".join(candidate.get("rss_summary", "").split()),
                    "source_kind": candidate.get("source_kind", "news search"),
                    "discovery_provider": candidate.get("discovery_provider", batch.get("job", {}).get("provider", "search")),
                    "discovery_query": candidate.get("discovery_query", batch.get("job", {}).get("query", topic)),
                })
                if len(leads) >= max(20, limit):
                    break
            if len(leads) >= max(20, limit):
                break
        return sources, run_trace, wiki_batch.get("reference_pages", []), leads

