# -*- coding: utf-8 -*-
"""Live Urban Dictionary lookup for BetterDict.

Invoked as:  python urban.py <term>

Urban Dictionary's `[term]` syntax for cross-references is converted to
proper links. Definitions are sorted by net upvotes (thumbs_up -
thumbs_down) and rendered into the preview pane.
"""

import os
import re
import sys

import alfred
import webfilter as wf

LIMIT = int(os.environ.get("URBAN_LIMIT", "8"))
SUBDIR = "urban"
ENDPOINT = "https://api.urbandictionary.com/v0/define"

BRACKET_RE = re.compile(r"\[([^\[\]]+)\]")


def linkify(text: str) -> str:
    """Turn [term] into HTML links to the term's UD page."""
    def repl(m):
        term = m.group(1)
        href = f"https://www.urbandictionary.com/define.php?term={wf.quote(term)}"
        return f'<a href="{href}">{wf.escape(term)}</a>'

    safe = wf.escape(text).replace("\r", "").replace("\n", "<br/>")
    # We escaped first so the regex now needs to match escaped brackets,
    # but `[` and `]` are not HTML-special so they survived escape().
    return BRACKET_RE.sub(repl, safe)


def fetch(query: str):
    url = f"{ENDPOINT}?{wf.urlencode({'term': query})}"
    data = wf.http_get_json(url)
    items = data.get("list", [])
    items.sort(
        key=lambda d: d.get("thumbs_up", 0) - d.get("thumbs_down", 0),
        reverse=True,
    )
    return items[:LIMIT]


def render_body(query: str, defs: list) -> str:
    if not defs:
        return f'<h1>{wf.escape(query)}</h1><p class="muted">No definitions.</p>'
    sections = [f"<h1>{wf.escape(query)}</h1>"]
    for i, d in enumerate(defs, 1):
        word = d.get("word") or query
        up = d.get("thumbs_up", 0)
        down = d.get("thumbs_down", 0)
        author = wf.escape(d.get("author") or "anon")
        permalink = wf.escape(d.get("permalink") or "")
        sections.append(
            f'<h2>{i}. {wf.escape(word)} '
            f'<span class="tag">👍 {up}</span>'
            f'<span class="tag">👎 {down}</span></h2>'
        )
        sections.append(f"<p>{linkify(d.get('definition',''))}</p>")
        example = d.get("example", "").strip()
        if example:
            sections.append(f"<blockquote>{linkify(example)}</blockquote>")
        sections.append(
            f'<p class="muted">— {author} '
            f'· <a href="{permalink}">permalink</a></p>'
        )
    return "".join(sections)


def short_subtitle(definition: str) -> str:
    text = re.sub(r"\[|\]", "", definition).replace("\n", " ").strip()
    return text[:160]


def render_focus(query: str, idx: int, d: dict) -> str:
    word = d.get("word") or query
    up = d.get("thumbs_up", 0)
    down = d.get("thumbs_down", 0)
    author = wf.escape(d.get("author") or "anon")
    permalink = wf.escape(d.get("permalink") or "")
    parts = [
        f'<div class="focus">',
        f'<h1>{wf.escape(word)} '
        f'<span class="tag">#{idx}</span>'
        f'<span class="tag">👍 {up}</span>'
        f'<span class="tag">👎 {down}</span></h1>',
        f"<p>{linkify(d.get('definition',''))}</p>",
    ]
    example = d.get("example", "").strip()
    if example:
        parts.append(f"<blockquote>{linkify(example)}</blockquote>")
    parts.append(
        f'<p class="muted">— {author}'
        + (f' · <a href="{permalink}">permalink</a>' if permalink else "")
        + "</p>"
    )
    parts.append("</div><hr/>")
    return "".join(parts)


def handler(query: str):
    defs = fetch(query)
    if not defs:
        return []
    overview = render_body(query, defs)

    items = []
    for i, d in enumerate(defs, 1):
        word = d.get("word") or query
        up = d.get("thumbs_up", 0)
        down = d.get("thumbs_down", 0)
        permalink = d.get("permalink") or "https://www.urbandictionary.com/"
        defid = d.get("defid") or i
        preview = wf.write_preview(
            SUBDIR,
            f"{query}::{defid}",
            render_focus(query, i, d) + overview,
        )
        items.append(
            alfred.Item(
                title=f"{i}. {word}",
                subtitle=f"👍 {up}  👎 {down}  · {short_subtitle(d.get('definition',''))}",
                arg=permalink,
                quicklookurl=preview,
            )
        )
    return items


def main():
    wf.run_filter(
        sys.argv,
        handler,
        empty_prompt=(
            "Type a slang term to define on Urban Dictionary",
            "Live results from urbandictionary.com",
        ),
        error_label="Urban Dictionary search failed",
    )


if __name__ == "__main__":
    main()
