# -*- coding: utf-8 -*-
"""Idempotently install the live Wikipedia script-filter into info.plist.

Adds:
  * a Script Filter (keyword `wiki`) that runs `./wiki.sh "$1"`
  * a connection from that filter to the existing
    "Open definition in browser" (HTML opener) node, so Return on a result
    opens the canonical Wikipedia page in the user's browser.

Re-running this is safe: if a script filter already carries the
"wiki live search" label, nothing is added.

Invoke with the path to the workflow's info.plist as argv[1], or rely on
the alfred_preferences/alfred_workflow_uid env vars to auto-locate it.
"""

import os
import sys

import alfred
import plist
from WorkflowGraph import WorkflowGraph

LABEL = "wiki live search"

SCRIPT = (
    'open -g ./AlfredExtraPane.app 2> /dev/null || true\n\n'
    'query="$1"\n\n'
    './wiki.sh "$query"'
)


def already_installed(wf_dict) -> bool:
    for uid, data in wf_dict.get("uidata", {}).items():
        if data.get("note") == LABEL:
            return True
    return False


def install(plist_path: str) -> bool:
    """Returns True if a change was made, False if it was already installed."""
    raw = plist.read(plist_path)
    if already_installed(raw):
        return False

    wf = WorkflowGraph(plist_path)
    script_filter = wf.newBashScriptFilter(
        note=LABEL,
        title="search Wikipedia",
        script=SCRIPT,
    )
    # Set the keyword the user types in Alfred.
    script_filter["config"]["keyword"] = "wiki"

    html_opener = wf.getObjWithLabel("Open definition in browser")
    if html_opener is None:
        raise RuntimeError(
            "Could not find 'Open definition in browser' node in info.plist; "
            "is this really the BetterDict workflow?"
        )
    wf.connect(src=script_filter, dst=html_opener)

    # Position somewhere sensible: just above the dummy script filter.
    dummy_sf = wf.getObjWithLabel("dummy script filter")
    if dummy_sf is not None:
        wf.setX(script_filter, wf.x(dummy_sf))
        wf.setY(script_filter, wf.y(dummy_sf) - 180)

    wf.save()
    return True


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
    changed = install(plist_path)
    if changed:
        print(f"Installed `wiki` script filter into {plist_path}")
    else:
        print("`wiki` script filter already installed; nothing to do.")


if __name__ == "__main__":
    main()
