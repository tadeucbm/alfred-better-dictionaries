# -*- coding: utf-8 -*-
"""Live thesaurus / word-relations search via Datamuse.

Invoked as:  python thes.py <word>

Datamuse exposes a single endpoint with different `rel_*` and `ml`/`sl`
flags for synonyms, antonyms, "means like", "sounds like", triggers, etc.
We hit the most useful ones in parallel and surface a flat ranked list of
related words. Each Alfred item's `arg` is the word, so Return passes it
to the connected output (e.g. open in browser does a Google "define:"
search; in your case you can rewire it to feed a dictionary script
filter if you want).
"""

import os
import sys
from concurrent.futures import ThreadPoolExecutor

import alfred
import webfilter as wf

LIMIT_PER_REL = int(os.environ.get("THES_LIMIT", "12"))
SUBDIR = "thes"
ENDPOINT = "https://api.datamuse.com/words"

# (label, query-param, emoji) — order is preview rendering order.
RELATIONS = [
    ("Synonyms",        {"rel_syn": ""},  "≈"),
    ("Antonyms",        {"rel_ant": ""},  "≠"),
    ("Means like",      {"ml": ""},       "~"),
    ("More general",    {"rel_spc": ""},  "↑"),
    ("More specific",   {"rel_gen": ""},  "↓"),
    ("Related",         {"rel_trg": ""},  "→"),
    ("Sounds like",     {"sl": ""},       "🔊"),
    ("Rhymes",          {"rel_rhy": ""},  "♪"),
]


def fetch_relation(word: str, params: dict):
    q = dict(params)
    # Set the actual word value for the rel_* / ml / sl flag.
    for k in q:
        q[k] = word
    q["max"] = LIMIT_PER_REL
    url = f"{ENDPOINT}?{wf.urlencode(q)}"
    try:
        return wf.http_get_json(url, timeout=3) or []
    except Exception:
        return []


def fetch_all(word: str) -> dict:
    """Return {label: [word_obj, ...]} for every relation in RELATIONS."""
    with ThreadPoolExecutor(max_workers=len(RELATIONS)) as pool:
        results = list(
            pool.map(lambda r: (r[0], fetch_relation(word, r[1])), RELATIONS)
        )
    return dict(results)


def render_body(word: str, grouped: dict) -> str:
    sections = []
    for label, _, marker in RELATIONS:
        words = grouped.get(label, [])
        if not words:
            continue
        lis = "".join(
            f'<li>{wf.escape(w["word"])}</li>' for w in words[:LIMIT_PER_REL]
        )
        sections.append(f"<h2>{marker} {wf.escape(label)}</h2><ul>{lis}</ul>")
    if not sections:
        sections.append('<p class="muted">No relations found.</p>')
    footer = (
        f'<p class="footer"><a href="https://www.datamuse.com/api/">'
        "Powered by Datamuse</a></p>"
    )
    return f"<h1>{wf.escape(word)}</h1>" + "".join(sections) + footer


def render_focus(word: str, relation_label: str, marker: str, query: str) -> str:
    """Per-item header so each Alfred selection has a distinct preview."""
    return (
        f'<div class="focus">'
        f'<h1>{wf.escape(word)}</h1>'
        f'<p class="muted">{marker} {wf.escape(relation_label.lower())} '
        f'of “{wf.escape(query)}”</p>'
        f'</div><hr/>'
    )


def render_overview_focus(query: str) -> str:
    return (
        f'<div class="focus">'
        f'<h1>{wf.escape(query)}</h1>'
        f'<p class="muted">Overview of all relations</p>'
        f'</div><hr/>'
    )


def handler(query: str):
    grouped = fetch_all(query)
    overview = render_body(query, grouped)

    items = []
    seen = set()
    # Overview entry — distinct preview file from any individual word.
    items.append(
        alfred.Item(
            title=query,
            subtitle="Overview of all relations (preview pane shows full list)",
            arg=query,
            quicklookurl=wf.write_preview(
                SUBDIR,
                f"{query}::__overview__",
                render_overview_focus(query) + overview,
            ),
        )
    )
    seen.add(query.lower())

    for label, _, marker in RELATIONS:
        for w in grouped.get(label, []):
            word = w["word"]
            if word.lower() in seen:
                continue
            seen.add(word.lower())
            preview = wf.write_preview(
                SUBDIR,
                f"{query}::{label}::{word}",
                render_focus(word, label, marker, query) + overview,
            )
            items.append(
                alfred.Item(
                    title=word,
                    subtitle=f"{marker} {label.lower()} of “{query}”",
                    arg=word,
                    quicklookurl=preview,
                )
            )
    return items


def main():
    wf.run_filter(
        sys.argv,
        handler,
        empty_prompt=(
            "Type a word for synonyms, antonyms, rhymes, related",
            "Powered by Datamuse",
        ),
        error_label="Datamuse search failed",
    )


if __name__ == "__main__":
    main()
