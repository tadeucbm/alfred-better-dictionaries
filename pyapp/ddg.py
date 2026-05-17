# -*- coding: utf-8 -*-
"""DuckDuckGo Instant Answer search for BetterDict.

Invoked as:  python ddg.py <query>

Surfaces:
  * `Answer` (zero-click calculations, conversions, etc.) when present
  * `AbstractText` + `Heading` (main entity summary)
  * `RelatedTopics` (disambiguation links, "people also asked" style)

Each item's `arg` is the relevant FirstURL so Return opens the source.
"""

import os
import sys

import alfred
import webfilter as wf

LIMIT = int(os.environ.get("DDG_LIMIT", "10"))
SUBDIR = "ddg"
ENDPOINT = "https://api.duckduckgo.com/"


def fetch(query: str) -> dict:
    url = (
        f"{ENDPOINT}?"
        + wf.urlencode(
            {
                "q": query,
                "format": "json",
                "no_html": "1",
                "no_redirect": "1",
                "skip_disambig": "0",
            }
        )
    )
    return wf.http_get_json(url)


def render_body(query: str, data: dict) -> str:
    parts = [f"<h1>{wf.escape(query)}</h1>"]

    answer = data.get("Answer")
    if answer:
        atype = data.get("AnswerType") or "answer"
        parts.append(
            f'<p><span class="tag">{wf.escape(atype)}</span> '
            f"<b>{wf.escape(str(answer))}</b></p>"
        )

    heading = data.get("Heading")
    abstract = data.get("AbstractText")
    abstract_url = data.get("AbstractURL")
    abstract_src = data.get("AbstractSource")
    if abstract:
        parts.append(f"<h2>{wf.escape(heading or '')}</h2>")
        parts.append(f"<p>{wf.escape(abstract)}</p>")
        if abstract_url:
            parts.append(
                f'<p class="footer">Source: '
                f'<a href="{wf.escape(abstract_url)}">'
                f"{wf.escape(abstract_src or abstract_url)}</a></p>"
            )

    definition = data.get("Definition")
    if definition and definition != abstract:
        parts.append(f"<h2>Definition</h2><p>{wf.escape(definition)}</p>")

    related = data.get("RelatedTopics") or []
    if related:
        parts.append("<h2>Related</h2><ul>")
        for r in related[:LIMIT]:
            if "Topics" in r:  # nested category
                continue
            text = r.get("Text") or ""
            url = r.get("FirstURL") or ""
            if not text:
                continue
            link = (
                f'<a href="{wf.escape(url)}">{wf.escape(text)}</a>'
                if url
                else wf.escape(text)
            )
            parts.append(f"<li>{link}</li>")
        parts.append("</ul>")

    return "".join(parts)


def focus_html(title: str, subtitle: str, url: str = "") -> str:
    link = (
        f' <a href="{wf.escape(url)}">↗</a>' if url else ""
    )
    return (
        f'<div class="focus">'
        f'<h1>{wf.escape(title)}{link}</h1>'
        f'<p>{wf.escape(subtitle)}</p>'
        f'</div><hr/>'
    )


def handler(query: str):
    data = fetch(query)
    overview = render_body(query, data)

    def make_preview(key: str, focus: str) -> str:
        return wf.write_preview(SUBDIR, f"{query}::{key}", focus + overview)

    items = []
    answer = data.get("Answer")
    abstract = data.get("AbstractText")
    abstract_url = data.get("AbstractURL")
    heading = data.get("Heading") or query

    if answer:
        items.append(
            alfred.Item(
                title=str(answer),
                subtitle=f"DDG · {data.get('AnswerType') or 'answer'}",
                arg=str(answer),
                quicklookurl=make_preview(
                    "answer",
                    focus_html(
                        str(answer),
                        f"DuckDuckGo {data.get('AnswerType') or 'answer'}",
                    ),
                ),
            )
        )

    if abstract:
        items.append(
            alfred.Item(
                title=heading,
                subtitle=abstract[:160],
                arg=abstract_url
                or f"https://duckduckgo.com/?q={wf.quote(query)}",
                quicklookurl=make_preview(
                    "abstract",
                    focus_html(heading, abstract, abstract_url or ""),
                ),
            )
        )

    for i, r in enumerate((data.get("RelatedTopics") or [])[:LIMIT]):
        if "Topics" in r:
            continue
        text = r.get("Text") or ""
        url = r.get("FirstURL") or ""
        if not text or not url:
            continue
        # Title is the segment before " - " (DDG convention).
        title = text.split(" - ", 1)[0]
        sub = text[len(title) + 3 :] if " - " in text else text
        items.append(
            alfred.Item(
                title=title,
                subtitle=sub[:160],
                arg=url,
                quicklookurl=make_preview(
                    f"related::{i}::{url}",
                    focus_html(title, sub or text, url),
                ),
            )
        )

    if not items:
        items.append(
            alfred.Item(
                title=f"Search DuckDuckGo for “{query}”",
                subtitle="No instant answer; opens duckduckgo.com",
                arg=f"https://duckduckgo.com/?q={wf.quote(query)}",
                quicklookurl=make_preview(
                    "fallback",
                    focus_html(
                        f"Search DuckDuckGo for “{query}”",
                        "No instant answer.",
                        f"https://duckduckgo.com/?q={wf.quote(query)}",
                    ),
                ),
            )
        )
    return items


def main():
    wf.run_filter(
        sys.argv,
        handler,
        empty_prompt=(
            "Type a query for DuckDuckGo Instant Answers",
            "facts, conversions, definitions, abbreviations",
        ),
        error_label="DuckDuckGo search failed",
    )


if __name__ == "__main__":
    main()
