# -*- coding: utf-8 -*-
"""Idempotently install all live web-API script filters into info.plist.

Adds Script Filters for: wiki, wikt, thes, urban, ddg.

Each filter:
  * runs `./<keyword>.sh "$1"` (with AlfredExtraPane prelaunch)
  * connects to the existing "Open definition in browser" HTML opener so
    Return on a result opens the canonical source URL in the user's browser

Re-running this is safe: filters whose `note` label already exists are
skipped; only the missing ones are added.

Invoke with the workflow's info.plist as argv[1], or rely on the
alfred_preferences env vars for auto-location.
"""

import os
import sys

import alfred
import plist
from WorkflowGraph import WorkflowGraph

# (keyword, label, title shown in Alfred GUI)
FILTERS = [
    # (keyword, label, title, output_kind)
    #   output_kind: "browser" -> wire to existing "Open definition in browser"
    #                "clipboard" -> wire to (auto-created) clipboard output
    ("wiki",  "wiki live search",  "search Wikipedia",            "browser"),
    ("wikt",  "wikt live search",  "search Wiktionary",           "browser"),
    ("thes",  "thes live search",  "thesaurus (Datamuse)",        "browser"),
    ("urban", "urban live search", "search Urban Dictionary",     "browser"),
    ("ddg",   "ddg live search",   "DuckDuckGo Instant Answer",   "browser"),
    ("tr",    "tr live translate", "translate PT → EN (on-device)",  "clipboard"),
    ("wr",    "wr live rewrite",   "rewrite EN (on-device)",         "clipboard"),
]

CLIPBOARD_LABEL = "copy result to clipboard"

SCRIPT_TEMPLATE = (
    'open -g ./AlfredExtraPane.app 2> /dev/null || true\n\n'
    'query="$1"\n\n'
    './{keyword}.sh "$query"'
)


def installed_labels(wf_dict) -> set:
    return {
        data.get("note")
        for data in wf_dict.get("uidata", {}).values()
        if data.get("note")
    }


def install(plist_path: str) -> list:
    """Returns the list of keywords that were newly installed."""
    raw = plist.read(plist_path)
    existing = installed_labels(raw)

    todo = [f for f in FILTERS if f[1] not in existing]
    if not todo:
        return []

    wf = WorkflowGraph(plist_path)
    html_opener = wf.getObjWithLabel("Open definition in browser")
    if html_opener is None:
        raise RuntimeError(
            "Could not find 'Open definition in browser' node in info.plist; "
            "is this really the BetterDict workflow?"
        )

    # Lazily create (or fetch) the shared clipboard output if any todo
    # filter needs it.
    clipboard = None
    if any(f[3] == "clipboard" for f in todo):
        clipboard = wf.getObjWithLabel(CLIPBOARD_LABEL)
        if clipboard is None:
            clipboard = wf.newClipboardOutput(note=CLIPBOARD_LABEL)
            # Position clipboard output to the right of the html opener.
            wf.setX(clipboard, wf.x(html_opener) + 220)
            wf.setY(clipboard, wf.y(html_opener))

    # Anchor stacking off the dummy script filter if present, else off the
    # HTML opener itself. Each new filter sits 130px above the previous.
    anchor = wf.getObjWithLabel("dummy script filter") or html_opener
    base_x = wf.x(anchor)
    base_y = wf.y(anchor) - 180

    offset_index = sum(
        1 for f in FILTERS if f[1] in existing
    )

    installed = []
    for i, (keyword, label, title, output_kind) in enumerate(todo):
        sf = wf.newBashScriptFilter(
            note=label,
            title=title,
            script=SCRIPT_TEMPLATE.format(keyword=keyword),
        )
        sf["config"]["keyword"] = keyword
        dst = clipboard if output_kind == "clipboard" else html_opener
        wf.connect(src=sf, dst=dst)
        wf.setX(sf, base_x)
        wf.setY(sf, base_y - (offset_index + i) * 130)
        installed.append(keyword)

    wf.save()
    return installed


def locate_plist() -> str:
    if len(sys.argv) > 1:
        return sys.argv[1]
    wf_dir = alfred.get_workflow_dir()
    if wf_dir is None:
        sys.exit(
            "Could not locate workflow info.plist. Pass it as an argument or "
            "run from within the workflow directory."
        )
    return os.path.join(wf_dir, "info.plist")


def main():
    plist_path = locate_plist()
    if not os.path.exists(plist_path):
        sys.exit(f"info.plist not found at: {plist_path}")
    installed = install(plist_path)
    if installed:
        print(f"Installed script filters: {', '.join(installed)}")
        print(f"  -> {plist_path}")
    else:
        print("All web filters already installed; nothing to do.")


if __name__ == "__main__":
    main()
