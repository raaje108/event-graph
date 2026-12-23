"""Web interface for the EventGraph research pipeline."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from collections import deque
from http import HTTPStatus
import time
from waitress import serve
import json
from pathlib import Path
import threading
import uuid

from research_agents.research_pipeline import parse_date, run_research

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()
WORKERS = ThreadPoolExecutor(max_workers=2, thread_name_prefix="eventgraph-research")


def _ui_report(report: dict) -> dict:
    """Keep the browser payload focused on graph, evidence, and source details."""
    articles = [
        {key: article.get(key, "") for key in
         ("title", "publisher", "url", "source_kind", "reference_page", "published_at", "fetch_status")}
        for article in report.get("articles", [])
    ]
    return {
        "topic": report.get("topic", ""),
        "topic_interpretation": report.get("topic_interpretation", ""),
        "generated_at": report.get("generated_at", ""),
        "cache_hit": report.get("cache_hit", False),
        "source_count": report.get("source_count", len(articles)),
        "timeline": report.get("timeline", []),
        "articles": articles,
        "source_details": [
            {key: source.get(key, "") for key in
             ("title", "publisher", "url", "source_kind", "fetch_status", "key_passages")}
            for source in report.get("source_details", [])
        ],
        "discovery_leads": report.get("discovery_leads", []),
        "agent_run": report.get("agent_run", []),
        "limitations": report.get("limitations", []),
    }


MAX_ACTIVE = 3
MAX_RESULTS = 12
STARTS = deque()
ASSETS = {"/index.html": "text/html", "/app.js": "text/javascript", "/app.css": "text/css"}
CSP = ("default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; "
       "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com")


def _run_job(job_id, topic, limit, start, end):
    with JOBS_LOCK:
        JOBS[job_id].update(status="running", message="Building your event graph…")
    try:
        result = _ui_report(run_research(topic, limit=limit, start=start, end=end))
        job = dict(status="completed", message="Research complete", result=result)
    except Exception:
        job = dict(status="failed", message="Research failed. Please try another topic.")
    with JOBS_LOCK:
        JOBS[job_id] = dict(job, expires=time.monotonic() + 1800)


def expire_jobs(now):
    # Called under JOBS_LOCK. Never discard queued or running work.
    for key in [k for k, job in JOBS.items() if job.get("expires", float("inf")) <= now]:
        del JOBS[key]
    while STARTS and STARTS[0] <= now - 60:
        STARTS.popleft()


def submit(data):
    if not isinstance(data, dict) or not isinstance(data.get("topic"), str):
        raise ValueError
    topic = " ".join(data["topic"].split())
    limit = data.get("limit", 20)
    if not 1 <= len(topic) <= 200 or type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError
    dates = [data.get(k) for k in ("start", "end")]
    if any(v is not None and not isinstance(v, str) for v in dates):
        raise ValueError
    start, end = map(parse_date, dates)
    if start and end and start > end:
        raise ValueError
    with JOBS_LOCK:
        now = time.monotonic()
        expire_jobs(now)
        active = sum("expires" not in job for job in JOBS.values())
        if active >= MAX_ACTIVE or len(STARTS) >= 6:
            return 429, {"error": "Research is busy. Please retry in a minute."}
        while len(JOBS) >= MAX_RESULTS:
            del JOBS[next(k for k, v in JOBS.items() if "expires" in v)]
        job_id = uuid.uuid4().hex
        STARTS.append(now)
        JOBS[job_id] = {"status": "queued", "message": "Queued for research"}
        WORKERS.submit(_run_job, job_id, topic, limit, start, end)
    return 202, {"job_id": job_id}


def api(env, path, method):
    if method == "GET" and path == "/api/health":
        return 200, {"status": "ok", "service": "EventGraph"}
    if method == "GET" and path.startswith("/api/jobs/"):
        with JOBS_LOCK:
            expire_jobs(time.monotonic())
            job = JOBS.get(path[len("/api/jobs/"):])
            if job:
                return 200, {k: v for k, v in job.items() if k != "expires"}
        return 404, {"error": "Research job not found"}
    if method == "POST" and path == "/api/research":
        if env.get("CONTENT_TYPE", "").partition(";")[0] != "application/json":
            return 415, {"error": "JSON required"}
        try:
            size = int(env.get("CONTENT_LENGTH") or "0")
            if not 2 <= size <= 16384:
                raise ValueError
            return submit(json.loads(env["wsgi.input"].read(size)))
        except (ValueError, TypeError, RecursionError):
            return 400, {"error": "Check the topic, dates and source limit (1–20)."}
    return 404, {"error": "Not found"}


def application(env, start_response):
    path, method = env["PATH_INFO"], env["REQUEST_METHOD"]
    if path == "/":
        path = "/index.html"
    if path in ASSETS and method in ("GET", "HEAD"):
        status, mime = 200, ASSETS[path]
        body = (WEB_DIR / path[1:]).read_bytes()
    else:
        status, payload = api(env, path, method)
        mime = "application/json"
        body = json.dumps(payload).encode()
    start_response(f"{status} {HTTPStatus(status).phrase}", [
        ("Content-Type", mime + "; charset=utf-8"), ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", CSP)])
    return [body if method != "HEAD" else b""]


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    serve(application, host=args.host, port=args.port, threads=4, connection_limit=64,
          max_request_body_size=16385, max_request_header_size=16384, channel_timeout=30)
