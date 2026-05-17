# -*- coding: utf-8 -*-
"""Live Wikipedia search for BetterDict.

Invoked as a script filter:  python wiki.py <query>
"""

import os
import sys
from concurrent.futures import ThreadPoolExecutor

import webfilter as wf

LANG = os.environ.get("WIKI_LANG", "en")
LIMIT = int(os.environ.get("WIKI_LIMIT", "8"))
SUBDIR = "wiki"


def opensearch(query: str):
    """Return list of (title, description, desktop_url) tuples."""
    url = (
        f"https://{LANG}.wikipedia.org/w/api.php?"
        + wf.urlencode(
            {
                "action": "opensearch",
                "search": query,
                "limit": LIMIT,
                "namespace": 0,
                "format": "json",
            }
        )
    )
    data = wf.http_get_json(url)
    titles, descriptions, urls = data[1], data[2], data[3]
    return list(zip(titles, descriptions, urls))


def fetch_summary(title: str) -> dict:
    url = (
        f"https://{LANG}.wikipedia.org/api/rest_v1/page/summary/"
        + wf.quote(title.replace(" ", "_"))
    )
    try:
        return wf.http_get_json(url)
    except Exception:
        return {}


def render_body(title: str, summary: dict, fallback_desc: str) -> str:
    extract_html = (
        summary.get("extract_html")
        or f"<p>{wf.escape(summary.get('extract') or fallback_desc or '')}</p>"
    )
    thumb = ""
    if "thumbnail" in summary and "source" in summary["thumbnail"]:
        src = wf.escape(summary["thumbnail"]["source"])
        thumb = (
            f'<img src="{src}" '
            'style="float:right;max-width:140px;margin:0 0 8px 12px;'
            'border-radius:4px;" />'
        )
    desc = wf.escape(summary.get("description") or "")
    desc_html = f'<p class="muted">{desc}</p>' if desc else ""
    page_url = summary.get("content_urls", {}).get("desktop", {}).get(
        "page", ""
    )
    footer = (
        f'<p class="footer"><a href="{wf.escape(page_url)}">'
        "Open on Wikipedia &rarr;</a></p>"
        if page_url
        else ""
    )
    return f"{thumb}<h1>{wf.escape(title)}</h1>{desc_html}{extract_html}{footer}"


def handler(query: str):
    results = opensearch(query)
    if not results:
        return []

    def make_item(triple):
        title, desc, url = triple
        summary = fetch_summary(title)
        body = render_body(title, summary, desc)
        path = wf.write_preview(SUBDIR, f"{LANG}:{title}", body)
        subtitle = (
            summary.get("description")
            or (summary.get("extract") or "").split("\n")[0][:160]
            or desc
            or url
        )
        return wf.open_url_item(title, subtitle, url, preview_html_path=path)

    with ThreadPoolExecutor(max_workers=min(LIMIT, 8)) as pool:
        return list(pool.map(make_item, results))


def main():
    wf.run_filter(
        sys.argv,
        handler,
        empty_prompt=(
            "Type to search Wikipedia",
            f"Live results from {LANG}.wikipedia.org",
        ),
        error_label="Wikipedia search failed",
    )


if __name__ == "__main__":
    main()
