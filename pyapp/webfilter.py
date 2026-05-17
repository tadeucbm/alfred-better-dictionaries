# -*- coding: utf-8 -*-
"""Shared helpers for live web-API script filters.

All filters follow the same pattern:
  1. Take a query string from argv.
  2. Hit one or more JSON HTTP endpoints (stdlib urllib only, no extra deps).
  3. For each result, write a small styled HTML preview to
     $alfred_workflow_data/<subdir>/<sha>.html
  4. Emit Alfred Script-Filter JSON on stdout.

This module centralises the HTTP, hashing, HTML scaffolding, and Alfred
output plumbing so each individual filter (wiki/thes/wikt/urban/ddg) stays
under ~80 lines of logic.
"""

import hashlib
import html as _html
import json
import os
import sys
import urllib.parse
import urllib.request
from typing import Callable, Iterable

import alfred

USER_AGENT = (
    "alfred-better-dictionaries/webfilter "
    "(+https://github.com/mr-pennyworth/alfred-better-dictionaries)"
)
DEFAULT_TIMEOUT = float(os.environ.get("WEBFILTER_TIMEOUT", "5"))

WORKFLOW_ID = "mr.pennyworth.betterDicts"


def workflow_data_dir() -> str:
    return os.environ.get(
        "alfred_workflow_data",
        alfred.default_workflow_data_dir(WORKFLOW_ID),
    )


def http_get(
    url: str,
    headers: dict | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> bytes:
    h = {"User-Agent": USER_AGENT}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def http_get_json(
    url: str,
    headers: dict | None = None,
    timeout: float = DEFAULT_TIMEOUT,
):
    return json.loads(http_get(url, headers=headers, timeout=timeout))


def urlencode(params: dict) -> str:
    return urllib.parse.urlencode(params)


def quote(s: str) -> str:
    return urllib.parse.quote(s, safe="")


def escape(s: str) -> str:
    return _html.escape(s or "")


def preview_dir(subdir: str) -> str:
    p = os.path.join(workflow_data_dir(), subdir)
    os.makedirs(p, exist_ok=True)
    return p


def preview_path(subdir: str, key: str) -> str:
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()
    return os.path.join(preview_dir(subdir), f"{digest}.html")


def write_preview(subdir: str, key: str, body_html: str) -> str:
    path = preview_path(subdir, key)
    with open(path, "w", encoding="utf-8") as f:
        f.write(wrap_html(body_html))
    return path


def wrap_html(inner: str, title: str = "") -> str:
    return f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8" />
  <title>{escape(title)}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, sans-serif;
            padding: 12px; line-height: 1.45; }}
    h1 {{ margin: 0 0 4px 0; font-size: 1.4em; }}
    h2 {{ margin: 16px 0 4px 0; font-size: 1.05em;
          text-transform: uppercase; letter-spacing: 0.05em;
          opacity: 0.6; }}
    ul {{ margin: 4px 0 0 0; padding-left: 20px; }}
    li {{ margin: 2px 0; }}
    .muted {{ opacity: 0.7; font-style: italic; }}
    .footer {{ margin-top: 16px; font-size: 0.85em; opacity: 0.6; }}
    a {{ color: inherit; }}
    blockquote {{ margin: 4px 0 8px 0; padding: 4px 10px;
                  border-left: 3px solid rgba(127,127,127,0.4);
                  opacity: 0.85; }}
    .tag {{ display: inline-block; padding: 1px 6px; border-radius: 3px;
            background: rgba(127,127,127,0.18); font-size: 0.85em;
            margin-right: 4px; }}
    .focus {{ padding: 8px 10px; margin-bottom: 8px; border-radius: 6px;
              background: rgba(120,170,255,0.10);
              border-left: 3px solid rgba(120,170,255,0.55); }}
    .focus h1, .focus h2 {{ margin-top: 0; }}
    hr {{ border: none; border-top: 1px solid rgba(127,127,127,0.25);
          margin: 12px 0; }}
  </style>
</head>
<body>
{inner}
</body>
</html>"""


def emit(items: Iterable[alfred.Item]) -> None:
    print(json.dumps({"items": [i.as_dict() for i in items]}, indent=2))


def empty_query_item(prompt: str, hint: str) -> alfred.Item:
    return alfred.Item(title=prompt, subtitle=hint, valid=False)


def error_item(label: str, detail: str) -> alfred.Item:
    return alfred.Item(title=label, subtitle=detail, valid=False)


def no_results_item(query: str, source: str) -> alfred.Item:
    return alfred.Item(
        title=f"No {source} results for “{query}”",
        valid=False,
    )


def run_filter(
    argv: list[str],
    handler: Callable[[str], list[alfred.Item]],
    empty_prompt: tuple[str, str],
    error_label: str,
) -> None:
    """Standard entry point. Parses argv, calls handler(query), handles
    empty/error cases uniformly, and prints Alfred JSON."""
    query = " ".join(argv[1:]).strip()
    if not query:
        emit([empty_query_item(*empty_prompt)])
        return
    try:
        items = handler(query)
    except Exception as e:  # noqa: BLE001 - we want to surface anything
        emit([error_item(error_label, f"{type(e).__name__}: {e}")])
        return
    if not items:
        emit([no_results_item(query, error_label.replace("failed", "").strip())])
        return
    emit(items)


def open_url_item(
    title: str,
    subtitle: str,
    url: str,
    preview_html_path: str | None = None,
) -> alfred.Item:
    """Standard Alfred item: Return opens `url`; preview-pane shows the
    local HTML file if provided, otherwise the URL itself."""
    return alfred.Item(
        title=title,
        subtitle=subtitle,
        arg=url,
        quicklookurl=preview_html_path or url,
    )
