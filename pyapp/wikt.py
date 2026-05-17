# -*- coding: utf-8 -*-
"""Live Wiktionary lookup for BetterDict.

Invoked as:  python wikt.py <word>

Uses MediaWiki opensearch on en.wiktionary.org for the candidate list, then
the REST `/page/definition/<word>` endpoint per result for the preview pane
(grouped by language and part-of-speech).
"""

import os
import sys
from concurrent.futures import ThreadPoolExecutor

import webfilter as wf

LANG = os.environ.get("WIKT_LANG", "en")
LIMIT = int(os.environ.get("WIKT_LIMIT", "8"))
SUBDIR = "wikt"


def opensearch(query: str):
    url = (
        f"https://{LANG}.wiktionary.org/w/api.php?"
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
    return list(zip(data[1], data[3]))  # (title, url)


def fetch_definitions(title: str) -> dict:
    """Returns {lang_code: [{partOfSpeech, language, definitions:[...]}]}."""
    url = (
        f"https://{LANG}.wiktionary.org/api/rest_v1/page/definition/"
        + wf.quote(title.replace(" ", "_"))
    )
    try:
        return wf.http_get_json(url)
    except Exception:
        return {}


def render_body(title: str, defs_by_lang: dict, page_url: str) -> str:
    sections = []
    for lang_code, entries in defs_by_lang.items():
        if not entries:
            continue
        # Use the human-readable language from the first entry.
        human = entries[0].get("language") or lang_code
        sections.append(f"<h2>{wf.escape(human)}</h2>")
        for entry in entries:
            pos = wf.escape(entry.get("partOfSpeech") or "")
            sections.append(f"<p><b>{pos}</b></p><ol>")
            for d in entry.get("definitions", []):
                # The API returns sanitized HTML in `definition`. Trust it.
                sections.append(f"<li>{d.get('definition','')}</li>")
                for ex in d.get("examples", [])[:2]:
                    sections.append(f"<blockquote>{ex}</blockquote>")
            sections.append("</ol>")
    if not sections:
        sections.append('<p class="muted">No definitions found.</p>')
    footer = (
        f'<p class="footer"><a href="{wf.escape(page_url)}">'
        "Open on Wiktionary &rarr;</a></p>"
    )
    return f"<h1>{wf.escape(title)}</h1>" + "".join(sections) + footer


def short_subtitle(defs_by_lang: dict, fallback: str) -> str:
    for entries in defs_by_lang.values():
        for entry in entries:
            for d in entry.get("definitions", []):
                # strip simple HTML tags for the subtitle
                import re
                text = re.sub(r"<[^>]+>", "", d.get("definition", ""))
                text = text.strip()
                if text:
                    return text[:160]
    return fallback


def handler(query: str):
    results = opensearch(query)
    if not results:
        return []

    def make_item(pair):
        title, url = pair
        defs = fetch_definitions(title)
        body = render_body(title, defs, url)
        path = wf.write_preview(SUBDIR, f"{LANG}:{title}", body)
        subtitle = short_subtitle(defs, url)
        return wf.open_url_item(title, subtitle, url, preview_html_path=path)

    with ThreadPoolExecutor(max_workers=min(LIMIT, 8)) as pool:
        return list(pool.map(make_item, results))


def main():
    wf.run_filter(
        sys.argv,
        handler,
        empty_prompt=(
            "Type a word to look up on Wiktionary",
            f"Live results from {LANG}.wiktionary.org",
        ),
        error_label="Wiktionary search failed",
    )


if __name__ == "__main__":
    main()
