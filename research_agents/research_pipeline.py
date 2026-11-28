from __future__ import annotations
from collections import OrderedDict
from copy import deepcopy
from dataclasses import asdict
from datetime import date, datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import threading
import time
from typing import Iterable

from .models import Article
from .research_planner_agent import ResearchPlannerAgent
from .source_research_orchestrator_agent import SourceResearchOrchestratorAgent
from .article_scraper_agent import ArticleScraperAgent
from .article_context_agent import ArticleContextAgent
from .timeline_analyst_agent import TimelineAnalystAgent
from .topic_relevance_agent import TopicRelevanceAgent
from .evidence_reviewer_agent import EvidenceReviewerAgent
from .event_conflict_reviewer_agent import EventConflictReviewerAgent
from .timeline_editor import TimelineEditor
from .report_writer_agent import ReportWriterAgent

_REPORT_CACHE: OrderedDict[tuple, tuple[float, dict]] = OrderedDict()
_REPORT_CACHE_LOCK = threading.Lock()
_REPORT_CACHE_TTL_SECONDS = 6 * 60 * 60
_REPORT_CACHE_MAX_ITEMS = 24

def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    return date.fromisoformat(value)


def run_research(topic: str, limit: int = 20, start: date | None = None,
                 end: date | None = None, extra_domains: Iterable[str] = ()) -> dict:
    """Return a recent successful same-topic report or run all research agents."""
    domains = tuple(sorted({str(domain).strip().casefold() for domain in extra_domains if str(domain).strip()}))
    cache_key = (" ".join(topic.split()).casefold(), limit,
                 start.isoformat() if start else None,
                 end.isoformat() if end else None, domains)
    now = time.monotonic()
    with _REPORT_CACHE_LOCK:
        cached = _REPORT_CACHE.get(cache_key)
        if cached and now - cached[0] < _REPORT_CACHE_TTL_SECONDS:
            _REPORT_CACHE.move_to_end(cache_key)
            result = deepcopy(cached[1])
            result["cache_hit"] = True
            result["limitations"] = [
                "Reused this successful topic report from the in-memory cache; its original generation time is shown above.",
                *result.get("limitations", []),
            ]
            return result
        if cached:
            del _REPORT_CACHE[cache_key]

    report = _run_research_uncached(topic, limit, start, end, domains)
    report["cache_hit"] = False
    # Never cache empty or clearly weak runs: a retry should get a fresh chance
    # to discover sources. Historical reports with evidence are stable enough
    # to reuse briefly, which avoids fluctuating RSS rankings on repeat searches.
    if report.get("source_count", 0) >= 3 and len(report.get("timeline", [])) >= 3:
        with _REPORT_CACHE_LOCK:
            _REPORT_CACHE[cache_key] = (time.monotonic(), deepcopy(report))
            _REPORT_CACHE.move_to_end(cache_key)
            while len(_REPORT_CACHE) > _REPORT_CACHE_MAX_ITEMS:
                _REPORT_CACHE.popitem(last=False)
    return report


def _run_research_uncached(topic: str, limit: int = 20, start: date | None = None,
                           end: date | None = None, extra_domains: Iterable[str] = ()) -> dict:
    """Run delegated discovery, extraction, evidence review, and timeline assembly."""
    source_orchestrator = SourceResearchOrchestratorAgent()
    sources, search_runs, wikipedia_pages, discovery_leads = source_orchestrator.research(topic, limit, extra_domains)

    scraper = ArticleScraperAgent()
    def scrape_safely(source: dict) -> Article:
        try:
            return scraper.scrape(source)
        except Exception as exc:
            # A malformed page or parser edge case should only affect that
            # source, not discard findings from every other publisher.
            return Article(
                title=source.get("title", "Untitled source"),
                url=source.get("url", ""),
                publisher=source.get("publisher", "Unknown publisher"),
                published_at=source.get("published_at", ""),
                paragraphs=[],
                fetch_status=f"fetch_error: {exc}",
                rss_summary=source.get("rss_summary", ""),
                source_kind=source.get("source_kind", "news search"),
                reference_page=source.get("reference_page", ""),
            )

    with ThreadPoolExecutor(max_workers=min(6, max(1, len(sources)))) as pool:
        articles = list(pool.map(scrape_safely, sources))

    context_agent = ArticleContextAgent()
    source_details = [
        {"title": article.title, "publisher": article.publisher, "url": article.url,
         "source_kind": article.source_kind, "reference_page": article.reference_page,
         "published_at": article.published_at, "fetch_status": article.fetch_status,
         "key_passages": context_agent.summarize(article, topic)}
        for article in articles
    ]

    analyst = TimelineAnalystAgent()
    with ThreadPoolExecutor(max_workers=3) as pool:
        event_batches = list(pool.map(analyst.analyze, articles))
    extracted_events = [event for batch in event_batches for event in batch]
    relevance_agent = TopicRelevanceAgent(topic)
    # Prefer the dated sentence itself, but use its local paragraph context as
    # a fallback for follow-up sentences that refer to the topic indirectly.
    # The extractor keeps only a nearby sentence in each event context, rather
    # than using the entire article where sidebars and biographies may appear.
    relevant_events = [event for event in extracted_events
                       if (relevance_agent.is_relevant_text(event["event"]) or
                           relevance_agent.is_relevant_text(event.get("context", "")))]
    irrelevant_event_count = len(extracted_events) - len(relevant_events)
    reviewed_events, rejected_events = EvidenceReviewerAgent().review(relevant_events, articles)
    reviewed_events, date_conflicts = EventConflictReviewerAgent().review(reviewed_events, topic)
    timeline = TimelineEditor.review(reviewed_events, start=start, end=end)
    limitations = [
        "The search engine is not exhaustive; source quality depends on its result ranking.",
        "Paywalls and blocked pages may leave only an RSS or metadata summary.",
        "Month/day dates without a year use the dominant year in that article and are labeled as inferred.",
        "Different sourced accounts are retained separately unless their dated sentences match exactly.",
        "Wikipedia references are supplementary pointers; each linked publisher page is fetched and checked separately.",
        "Year-only extraction currently covers CE years from 1000 onward; BCE dates and many localized date formats are not normalized yet.",
    ]
    failed_searches = [entry for entry in search_runs if entry.get("error")]
    if failed_searches:
        providers = ", ".join(dict.fromkeys(entry["provider"] for entry in failed_searches))
        limitations.append(f"Some discovery requests failed ({len(failed_searches)}); affected providers: {providers}. Results may be incomplete.")
    failed_pages = [article for article in articles if article.fetch_status != "ok"]
    if failed_pages:
        limitations.append(f"{len(failed_pages)} of {len(articles)} selected pages could not be fully extracted. Their individual statuses are listed with the sources.")
    if not sources:
        limitations.append("No candidate passed trusted-source selection. The discovery leads below are unverified search metadata and are not used as timeline evidence.")
    if not timeline and not source_details and not discovery_leads:
        limitations.append("No source content was reachable for this run. Check the internet connection, RSS/API access, and firewall settings, then retry. EventGraph will not invent facts when its sources return nothing.")

    report = {
        "topic": topic,
        "topic_interpretation": ResearchPlannerAgent.context_for(topic)["normalized_topic"],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": "Delegated multi-agent research: parallel search, publisher verification, parallel scraping, context extraction, dated event analysis, evidence review, and timeline editing",
        "agent_run": [
            {"agent": "ResearchPlannerAgent", "status": "completed", "delegated_search_tasks": len(search_runs)},
            {"agent": "NewsSearchAgent", "status": "partial" if failed_searches else "completed", "tasks": search_runs},
            {"agent": "WikipediaReferenceAgent", "status": "completed", "reference_pages": wikipedia_pages},
            {"agent": "SourceQualityAgent", "status": "partial" if not sources else "completed", "trusted_sources_selected": len(sources)},
            {"agent": "ArticleScraperAgent", "status": "completed", "pages_scraped": len(articles)},
            {"agent": "ArticleContextAgent", "status": "completed", "source_briefs_created": len(source_details)},
            {"agent": "TimelineAnalystAgent", "status": "completed", "event_claims_extracted": len(extracted_events)},
            {"agent": "TopicRelevanceAgent", "status": "completed", "claims_kept": len(relevant_events), "off_topic_claims_removed": irrelevant_event_count},
            {"agent": "EvidenceReviewerAgent", "status": "completed", "claims_supported": len(reviewed_events), "claims_rejected": len(rejected_events)},
            {"agent": "EventConflictReviewerAgent", "status": "completed", "conflicting_dates": date_conflicts},
            {"agent": "TimelineEditor", "status": "completed", "timeline_entries": len(timeline)},
            {"agent": "ReportWriterAgent", "status": "completed"},
        ],
        "limitations": limitations,
        "source_count": len(sources),
        "discovery_leads": discovery_leads,
        "rejected_event_claims": len(rejected_events),
        "articles": [asdict(article) for article in articles],
        "source_details": source_details,
        "timeline": timeline,
    }
    report["overview"] = ReportWriterAgent().create_overview(report)
    return report

