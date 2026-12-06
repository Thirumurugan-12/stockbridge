"""Checklist retrieval through Gemini Enterprise (Discovery Engine search).

If GE_ENGINE_ID is set, queries go to the Gemini Enterprise app's engine and the
returned document links are shown in the request. Otherwise a local corpus built
from ../enterprise_docs is searched and returns the same shape, with
source="local" so the UI never presents fallback results as Enterprise results.
"""
from __future__ import annotations

import logging
import os
import re
from functools import lru_cache
from pathlib import Path

log = logging.getLogger("stockbridge.enterprise")
DOCS_DIR = Path(__file__).resolve().parents[2] / "enterprise_docs"


def _cfg() -> dict | None:
    engine = os.environ.get("GE_ENGINE_ID")
    project = os.environ.get("GE_PROJECT") or os.environ.get("GOOGLE_CLOUD_PROJECT")
    if not (engine and project):
        return None
    return {"project": project, "location": os.environ.get("GE_LOCATION", "global"), "engine": engine}


def status() -> dict:
    c = _cfg()
    return {"mode": "enterprise" if c else "local", "engine": c["engine"] if c else None}


@lru_cache(maxsize=1)
def _client():
    from google.api_core.client_options import ClientOptions
    from google.cloud import discoveryengine_v1 as de

    c = _cfg()
    opts = ClientOptions(api_endpoint=f"{c['location']}-discoveryengine.googleapis.com") if c["location"] != "global" else None
    from .gcp import credentials
    return de.SearchServiceClient(client_options=opts, credentials=credentials())


def _enterprise_search(query: str, n: int) -> list[dict]:
    from google.cloud import discoveryengine_v1 as de

    c = _cfg()
    serving = (f"projects/{c['project']}/locations/{c['location']}/collections/default_collection/"
               f"engines/{c['engine']}/servingConfigs/default_search")
    req = de.SearchRequest(
        serving_config=serving,
        query=query,
        page_size=n,
        content_search_spec=de.SearchRequest.ContentSearchSpec(
            snippet_spec=de.SearchRequest.ContentSearchSpec.SnippetSpec(return_snippet=True),
            extractive_content_spec=de.SearchRequest.ContentSearchSpec.ExtractiveContentSpec(max_extractive_answer_count=1),
        ),
    )
    out = []
    for r in _client().search(req).results:
        d = r.document
        data = dict(d.derived_struct_data or {})
        answers = data.get("extractive_answers") or []
        snippets = data.get("snippets") or []
        text = ""
        if answers:
            text = dict(answers[0]).get("content", "")
        elif snippets:
            text = dict(snippets[0]).get("snippet", "")
        link = data.get("link") or ""
        if link.startswith("gs://"):  # our SOPs are mirrored locally as readable pages
            link = "/sources/" + link.rsplit("/", 1)[-1].replace(".html", ".md")
        out.append({"title": data.get("title") or d.id, "text": re.sub(r"<[^>]+>", "", text), "link": link, "source": "gemini-enterprise"})
    return out


@lru_cache(maxsize=1)
def _corpus() -> list[dict]:
    sections = []
    for path in sorted(DOCS_DIR.glob("*.md")):
        title = path.stem.replace("-", " ").title()
        current, buf = None, []
        for line in path.read_text().splitlines() + ["## __end__"]:
            if line.startswith("# "):
                title = line[2:].strip()
            elif line.startswith("## "):
                if current:
                    sections.append({"doc": path.name, "title": title, "section": current, "text": " ".join(buf).strip()})
                current, buf = line[3:].strip(), []
            elif current and line.strip() and not line.startswith(">"):
                buf.append(line.strip("- ").strip())
    return sections


def _local_search(query: str, n: int) -> list[dict]:
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2]
    scored = []
    for s in _corpus():
        hay = (s["section"] + " " + s["text"]).lower()
        score = sum(hay.count(w) for w in words)
        if score:
            scored.append((score, s))
    scored.sort(key=lambda x: -x[0])
    out = []
    for _, s in scored[:n]:
        anchor = s["section"].split(" ")[0] if re.match(r"^\d", s["section"]) else s["section"].lower().replace(" ", "-")
        out.append({
            "title": f"{s['title']} · {s['section']}",
            "text": s["text"].replace("**", ""),
            "link": f"/sources/{s['doc']}#{anchor}",
            "source": "local",
        })
    return out


def search(query: str, n: int = 3) -> list[dict]:
    if _cfg():
        try:
            hits = _enterprise_search(query, n)
            if hits:
                return hits
            log.info("Gemini Enterprise returned no results (index warming?); using local corpus")
            return [dict(r, source="local-fallback") for r in _local_search(query, n)]
        except Exception as e:  # network or permission problem: degrade, say so
            log.warning("Gemini Enterprise search failed, using local corpus: %s", e)
            return [dict(r, source="local-fallback") for r in _local_search(query, n)]
    return _local_search(query, n)


_cache: dict[str, list[dict]] = {}


def checklist_for(item: dict) -> dict:
    """Required fields and pickup rules relevant to one item, with sources."""
    q = f"{item['category']} {item['name']} issue unit {item['issue_unit']} indent required fields partial issue"
    results = _cache.get(q) or search(q, n=3)
    if results and results[0].get("source") == "gemini-enterprise":
        _cache[q] = results
    return {
        "item_code": item["code"],
        "required": ["Item code", "Pack size", f"Quantity in {item['issue_unit']}s", "Pickup slot"],
        "issue_unit": item["issue_unit"],
        "pack_desc": item["pack_desc"],
        "sources": results,
        **status(),
    }
