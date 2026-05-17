"""Streaming-LLM helper for Alfred Script Filters.

The on-device FoundationModels call takes ~2 seconds for the kinds of
JSON outputs we ask for in `tr` and `wr`. Rather than block the script
filter for that long, we:

  1. On the FIRST invocation for a given query: spawn `fm --stream` in
     the background, redirecting its stdout to a sidecar file. The
     sidecar accumulates one line per cumulative snapshot of the model's
     response. Return an Alfred JSON response with `rerun` set so Alfred
     re-invokes the script ~every 0.3s.

  2. On SUBSEQUENT invocations for the same query: read the latest line
     of the sidecar (the most recent cumulative snapshot), parse it
     leniently as JSON (truncated/partial JSON gets repaired), and
     return Alfred items for whatever pieces have arrived so far. Keep
     `rerun` set until the sidecar producer process has exited.

  3. When the producer has exited, return the final items WITHOUT a
     `rerun`, ending the polling loop.

A query is identified by a SHA1 hash so different queries get different
sidecar files. Stale files are reaped on each invocation (anything older
than `_STALE_AFTER_SEC`).
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

import alfred
import llm  # for _parse_json_lenient
import webfilter as wf

# Where sidecar files live. Workflow data dir is set by Alfred.
_DATA_DIR = Path(
    os.environ.get(
        "alfred_workflow_data",
        Path.home()
        / "Library/Application Support/Alfred/Workflow Data/mr.pennyworth.betterDicts",
    )
) / "stream"

_STALE_AFTER_SEC = 30 * 60  # 30 minutes
_RERUN_INTERVAL = 0.3       # seconds between Alfred re-invocations
_PRODUCER_GRACE = 5.0       # seconds to wait for producer pid file


def _hash(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]


@dataclass
class _Sidecar:
    """Triple of files for one in-flight LLM call.

    out:    cumulative snapshots, one per line (escaped: '\\\\' for
            backslash, '\\n' for newline).
    pid:    the producer's PID; absent once the producer has exited.
    err:    stderr from the producer (for diagnostics on failure).
    """
    out: Path
    pid: Path
    err: Path

    @classmethod
    def for_query(cls, keyword: str, query: str) -> "_Sidecar":
        _DATA_DIR.mkdir(parents=True, exist_ok=True)
        h = _hash(query)
        return cls(
            out=_DATA_DIR / f"{keyword}-{h}.out",
            pid=_DATA_DIR / f"{keyword}-{h}.pid",
            err=_DATA_DIR / f"{keyword}-{h}.err",
        )


def _producer_alive(sc: _Sidecar) -> bool:
    """True if the background `fm` process for this sidecar is still
    running. Returns False on missing pid file or dead process."""
    try:
        pid = int(sc.pid.read_text().strip())
    except (FileNotFoundError, ValueError):
        return False
    try:
        # Signal 0 only checks for existence; doesn't actually signal.
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        # Process exists but we don't own it; treat as alive to be safe.
        return True


def _spawn_producer(
    sc: _Sidecar, system: str, user: str, max_tokens: int
) -> None:
    """Fire-and-forget launch of `fm --stream`. Stdout goes to sc.out,
    stderr to sc.err, pid to sc.pid. The child outlives this script."""
    payload = json.dumps(
        {"system": system, "user": user, "max_tokens": max_tokens}
    ).encode("utf-8")

    # Make sure files are fresh.
    for p in (sc.out, sc.err, sc.pid):
        try:
            p.unlink()
        except FileNotFoundError:
            pass

    out_fh = open(sc.out, "wb")
    err_fh = open(sc.err, "wb")
    proc = subprocess.Popen(
        [llm._fm_binary(), "--stream"],
        stdin=subprocess.PIPE,
        stdout=out_fh,
        stderr=err_fh,
        # Detach from this script so Alfred-killing-tr.py doesn't kill fm.
        start_new_session=True,
    )
    assert proc.stdin is not None
    proc.stdin.write(payload)
    proc.stdin.close()
    sc.pid.write_text(str(proc.pid))


def _last_snapshot(sc: _Sidecar) -> str | None:
    """Return the most recent cumulative snapshot from the sidecar, with
    escaping reversed. None if no snapshots yet."""
    try:
        raw = sc.out.read_bytes()
    except FileNotFoundError:
        return None
    if not raw:
        return None
    # Each line is one cumulative snapshot. Take the last complete line.
    lines = raw.split(b"\n")
    # Last element is empty if file ends with '\n'; otherwise it's a
    # partial in-flight write. Either way, the last *complete* line is
    # at index -2 (if the file ends in '\n') or -1 (if it doesn't, and
    # we're willing to risk a torn write — we are, because it's our own
    # process and writes are line-buffered + synchronized).
    candidates = [ln for ln in lines if ln]
    if not candidates:
        return None
    last = candidates[-1].decode("utf-8", errors="replace")
    # Reverse the escaping done in fm.swift writeLine().
    return last.replace("\\n", "\n").replace("\\\\", "\\")


def _reap_stale(keyword: str) -> None:
    """Delete sidecar files older than _STALE_AFTER_SEC. Best-effort."""
    if not _DATA_DIR.exists():
        return
    cutoff = time.time() - _STALE_AFTER_SEC
    for p in _DATA_DIR.glob(f"{keyword}-*"):
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink()
        except OSError:
            pass


def _kill_other_queries(keyword: str, current_hash: str) -> None:
    """When the user is typing live, every keystroke spawns a producer
    for a new query hash. Earlier prefixes' producers keep running and
    starve the active query of compute. Before we spawn (or even just
    poll) the current query, look for sidecar pid files belonging to
    OTHER hashes for the same keyword and SIGTERM them, then delete
    their sidecars so we don't accidentally read stale output."""
    if not _DATA_DIR.exists():
        return
    keep_prefix = f"{keyword}-{current_hash}"
    for pid_file in _DATA_DIR.glob(f"{keyword}-*.pid"):
        stem = pid_file.stem  # e.g. 'tr-abc123'
        if stem == keep_prefix:
            continue
        try:
            pid = int(pid_file.read_text().strip())
        except (FileNotFoundError, ValueError):
            pid = None
        if pid is not None:
            try:
                os.kill(pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
        # Remove the whole triple so a future query with this hash
        # starts clean.
        for ext in (".pid", ".out", ".err"):
            try:
                (_DATA_DIR / f"{stem}{ext}").unlink()
            except FileNotFoundError:
                pass


def _emit(items: Iterable[alfred.Item], rerun: float | None = None) -> None:
    """Like webfilter.emit but supports Alfred's `rerun` (0.1-5.0)."""
    payload: dict = {"items": [i.as_dict() for i in items]}
    if rerun is not None:
        payload["rerun"] = max(0.1, min(5.0, rerun))
    print(json.dumps(payload, indent=2))


def run_streaming(
    *,
    keyword: str,
    query: str,
    system: str,
    user: str,
    max_tokens: int,
    items_from_partial: Callable[[str, dict], list[alfred.Item]],
    placeholder: alfred.Item,
    error_label: str,
) -> None:
    """The main entry point for streaming Script Filters.

    Args:
      keyword:  short identifier ('tr', 'wr') used in sidecar filenames.
      query:    the user's query (used for hashing + the parsed handler).
      system:   system prompt for the LLM.
      user:     user prompt for the LLM (already wrapped, etc).
      max_tokens: cap for the model's response.
      items_from_partial: callable (query, parsed_dict) -> list of Items.
                          Called each rerun with whatever we've parsed so
                          far. May raise; we surface the exception.
      placeholder: shown when no snapshot is available yet.
      error_label: prefix shown if the producer fails.
    """
    _reap_stale(keyword)
    sc = _Sidecar.for_query(keyword, query)
    # Kill any in-flight producers for prefix queries so the user's
    # latest input gets full compute attention.
    _kill_other_queries(keyword, _hash(query))

    # Spawn producer if no sidecar yet.
    if not sc.out.exists() and not sc.pid.exists():
        try:
            _spawn_producer(sc, system, user, max_tokens)
        except Exception as e:  # noqa: BLE001
            _emit([wf.error_item(error_label, f"spawn failed: {e}")])
            return

    snapshot = _last_snapshot(sc)
    alive = _producer_alive(sc)

    # Producer has exited but produced nothing → check stderr for an
    # error message from fm.
    if not alive and not snapshot:
        try:
            err = sc.err.read_text(errors="replace").strip()
        except FileNotFoundError:
            err = ""
        msg = err or "no output from on-device model"
        _emit([wf.error_item(error_label, msg[:200])])
        return

    # No snapshot yet, but producer is still working → placeholder + rerun.
    if not snapshot:
        _emit([placeholder], rerun=_RERUN_INTERVAL)
        return

    # Try parsing whatever we have. The lenient parser handles truncation.
    try:
        parsed = llm._parse_json_lenient(snapshot)
    except ValueError:
        # Snapshot exists but isn't parseable yet (e.g. less than one
        # complete field). Show placeholder + keep polling.
        if alive:
            _emit([placeholder], rerun=_RERUN_INTERVAL)
        else:
            _emit(
                [wf.error_item(error_label, "model output not parseable")]
            )
        return

    try:
        items = items_from_partial(query, parsed)
    except Exception as e:  # noqa: BLE001
        _emit([wf.error_item(error_label, f"{type(e).__name__}: {e}")])
        return

    if not items:
        # Parsed something but no items rendered yet → placeholder + rerun
        # (only if producer still has time to finish).
        if alive:
            _emit([placeholder], rerun=_RERUN_INTERVAL)
        else:
            _emit([wf.no_results_item(query, error_label.replace("failed", "").strip())])
        return

    _emit(items, rerun=_RERUN_INTERVAL if alive else None)
