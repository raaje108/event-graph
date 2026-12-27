![Chronicle · Research timelines](project-cover.svg)

# Chronicle · Research timelines

Give Chronicle a topic and it builds a chronology from dated source passages. It keeps unverified search leads separate from evidence and writes Markdown and JSON reports without an LLM API key.

[Explore the Silicon Valley Bank example](svb_timeline.json) · [Read the evidence checks](research_agents/evidence_reviewer_agent.py) · [Review the date tests](test_dates.py)

```mermaid
flowchart LR
    A[Topic] --> B[Find sources] --> C[Extract dated passages] --> D[Review evidence] --> E[Timeline]
```

## Quick start

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python topic_timeline.py "French Revolution" --output french_revolution_timeline.md --json french_revolution_timeline.json
```

To research another topic, replace `French Revolution`. For example:

```powershell
python topic_timeline.py "Ayodhya land dispute" --output ayodhya_timeline.md --json ayodhya_timeline.json
```

No LLM API key is required. The output links dated statements to the page text used as evidence. Wikipedia article text can provide historical chronology, with linked publisher references listed separately. Search snippets and headlines are not treated as evidence for timeline events.

If a page is blocked or no claim has a verifiable date, the report still shows extracted source passages. If no source passes verification, it shows RSS/Wikipedia discovery leads separately as unverified metadata, along with the failed provider attempts. These leads never become timeline evidence. If all network sources are unreachable, the report explains that limitation instead of fabricating facts.

Successful results with at least three sources and three reviewed events are cached in memory for six hours. Repeating the same topic during that period reuses the cited report, avoiding changes caused by fluctuating RSS rankings; empty or sparse results are not cached. The cache is cleared when the process restarts.

## Web interface

Start the local EventGraph interface with:

```powershell
python web_app.py
```

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000). Enter a topic to launch the same multi-agent research pipeline. The graph connects dated events in chronological order; select a node to read its context and open its evidence links. Use `Ctrl+C` in the terminal to stop the local server. The server binds to localhost by default.

## Deploy on Render

The repository includes a `render.yaml` Blueprint for a Python web service. Push the project to GitHub, create a Blueprint in Render from this repository, review the service settings, and apply it. The Blueprint installs `requirements.txt`, starts `web_app.py` on Render's assigned port, and checks `/api/health`. No AI key or other environment secret is required.

The included Blueprint uses Render's Free plan for demos. Free services can sleep when idle and have outbound-traffic limits. This is a public demo. The server admits six jobs per minute globally, with at most three outstanding jobs and 20 sources per job. Results expire after 30 minutes or earlier under load. Avoid sensitive topics. Searches go to external providers. The scraper accepts only public HTTPS destinations and rechecks each redirect.

## Agents

- `ResearchPlannerAgent` creates topic-specific search queries.
- `NewsSearchAgent` workers search news RSS feeds concurrently.
- `WikipediaReferenceAgent` finds relevant Wikipedia pages, their dated text, and cited sources.
- `SourceQualityAgent` filters and ranks sources.
- `ArticleScraperAgent` workers fetch pages concurrently.
- `ArticleContextAgent` selects topic-related passages.
- `TimelineAnalystAgent` extracts dated claims.
- `TopicRelevanceAgent` filters unrelated claims.
- `EvidenceReviewerAgent` checks extracted evidence against fetched page text.
- `EventConflictReviewerAgent` flags likely date conflicts.
- `TimelineEditor` orders and merges supported claims.
- `ReportWriterAgent` writes the final Markdown report.

More detail is in [SUMMARY_DOCUMENTATION.md](SUMMARY_DOCUMENTATION.md).

## Code layout

Each agent has its own module under `research_agents/`. `research_agents/research_pipeline.py` coordinates the agents and passes their outputs through discovery, scraping, extraction, review, and reporting. `topic_timeline.py` remains the compatible command-line launcher.

```text
web_app.py
web/
  index.html
  app.css
  app.js
research_agents/
  research_planner_agent.py
  news_search_agent.py
  wikipedia_reference_agent.py
  source_quality_agent.py
  source_research_orchestrator_agent.py
  page_reader.py
  article_scraper_agent.py
  article_context_agent.py
  event_extractor.py
  timeline_analyst_agent.py
  topic_relevance_agent.py
  evidence_reviewer_agent.py
  event_conflict_reviewer_agent.py
  timeline_editor.py
  report_writer_agent.py
  research_pipeline.py
  models.py
  constants.py
```

## Existing NLP coursework artifacts

The folder also includes the original SVB scraping, preprocessing, TF-IDF/vector preparation pipeline, sample datasets and reports, and notebooks. These artifacts are included in the repository.

## Limitations

- Search coverage depends on the available RSS results.
- Publisher pages can block scraping or require subscriptions.
- When a page cannot be fetched, its RSS snippet may be shown for context, but it cannot create timeline entries.
- Historical coverage depends on the relevant encyclopedia and publisher pages being reachable and containing dated text.
- The timeline skips missing years, ambiguous numeric dates, future dates and navigation tables. It requires a date in the cited sentence and displays calendar dates in UTC.
- The date extractor currently recognizes English dates and year-only CE dates from 1000 onward; BCE and many localized date formats are not normalized yet.
- The date extractor does not invent missing dates or resolve uncertain chronology without evidence.

---

[More projects by Keshav Bhardwaj](https://raaje108.github.io/raaje108/)
