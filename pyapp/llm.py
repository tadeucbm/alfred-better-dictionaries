# -*- coding: utf-8 -*-
"""On-device LLM client backed by Apple's FoundationModels framework.

Calls the bundled `pyapp/fm` Swift helper, which expects a JSON prompt on
stdin and writes raw model text to stdout. We instruct the model to emit
JSON, then parse it here.

Requirements:
  * macOS 26+ on Apple Silicon
  * Apple Intelligence enabled (System Settings → Apple Intelligence & Siri)
  * The on-device model must be downloaded (happens automatically once AI
    is enabled; can take several GB and several minutes the first time)
"""

import json
import os
import subprocess

import webfilter as wf

DEFAULT_TIMEOUT = float(os.environ.get("FM_TIMEOUT", "30"))


class LLMError(Exception):
    pass


class UnavailableError(LLMError):
    """The on-device model is not available (Apple Intelligence off,
    model still downloading, or unsupported hardware)."""


def _fm_binary() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "fm")
    if not os.path.exists(path):
        raise LLMError(
            f"fm helper not found at {path}. Re-run setup or rebuild with: "
            "swiftc -O pyapp/fm.swift -o pyapp/fm -framework FoundationModels"
        )
    return path


def _strip_code_fences(s: str) -> str:
    """Models sometimes wrap JSON in ```json ... ``` fences."""
    s = s.strip()
    if s.startswith("```"):
        # Drop first line (``` or ```json) and the closing fence.
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    return s


def _extract_json_object(s: str) -> str:
    """Find the first balanced JSON object in `s` and return it.

    The on-device model sometimes prefixes prose like
    'Here are four ways…' before the JSON, or wraps it in ```json fences.
    We first try fence-stripping; if that doesn't produce valid JSON, we
    locate the first '{' and walk forward tracking brace depth (respecting
    string literals) to find the matching '}'.
    """
    s = _strip_code_fences(s)
    if s.startswith("{"):
        return s
    start = s.find("{")
    if start == -1:
        return s  # nothing we can do; let json.loads raise
    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(s)):
        ch = s[i]
        if escape:
            escape = False
            continue
        if ch == "\\" and in_string:
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return s[start : i + 1]
    return s[start:]  # unbalanced; let parser report it


def _try_repair_truncated_json(s: str) -> str | None:
    """If the model's output was cut off mid-JSON, attempt a minimal
    repair: close any open string, then balance brackets. Returns None
    if we can't make sense of it."""
    if not s.strip().startswith("{"):
        return None
    in_string = False
    escape = False
    stack = []
    for ch in s:
        if escape:
            escape = False
            continue
        if ch == "\\" and in_string:
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if stack and ((ch == "}" and stack[-1] == "{") or
                          (ch == "]" and stack[-1] == "[")):
                stack.pop()
    repaired = s
    if in_string:
        # The string was opened but never closed. Preserve every
        # character that was emitted so far and just append the closing
        # quote. Drop a dangling escape backslash if present (it would
        # consume the quote we're about to add).
        if repaired.endswith("\\"):
            repaired = repaired[:-1]
        repaired += '"'
    # Strip a trailing comma that would invalidate JSON (common when
    # the model just emitted "...", and is mid-way through the next key).
    repaired_stripped = repaired.rstrip()
    if repaired_stripped.endswith(","):
        repaired = repaired_stripped[:-1]
    for opener in reversed(stack):
        repaired += "}" if opener == "{" else "]"
    return repaired


def _parse_json_lenient(raw: str):
    """Parse the model's response, tolerating fences, prose preambles,
    and truncated tails."""
    cleaned = _extract_json_object(raw)
    try:
        return json.loads(cleaned)
    except ValueError:
        pass

    repaired = _try_repair_truncated_json(cleaned)
    if repaired:
        try:
            return json.loads(repaired)
        except ValueError:
            pass
        # Last resort: progressively drop the trailing item from the
        # outermost object/array (the half-emitted key or value) until
        # we either parse or give up. Strip closing brackets, drop
        # everything after the last comma at depth 1, then re-balance.
        body = repaired.rstrip()
        # Strip trailing closers we just appended.
        while body and body[-1] in "}]":
            body = body[:-1].rstrip()
        # Walk to the last comma at depth 1, trim it.
        depth = 0
        in_string = False
        escape = False
        last_safe = -1
        for i, ch in enumerate(body):
            if escape:
                escape = False
                continue
            if ch == "\\" and in_string:
                escape = True
                continue
            if ch == '"':
                in_string = not in_string
                continue
            if in_string:
                continue
            if ch in "{[":
                depth += 1
            elif ch in "}]":
                depth -= 1
            elif ch == "," and depth == 1:
                last_safe = i
        if last_safe > 0:
            trimmed = body[:last_safe]
            # Re-balance by re-running the repair on the trimmed body.
            rebalanced = _try_repair_truncated_json(trimmed)
            if rebalanced:
                try:
                    return json.loads(rebalanced)
                except ValueError:
                    pass

    raise ValueError("could not parse model output as JSON")


def chat_json(
    system: str,
    user: str,
    schema_hint: str = "",
    max_tokens: int = 600,
    timeout: float = DEFAULT_TIMEOUT,
    **_unused,
) -> dict:
    """Run the FM helper with a system+user prompt; return parsed JSON.

    The model is told (via system prompt + schema_hint) to return ONLY a
    JSON object. We strip code fences defensively before parsing.
    """
    full_system = system
    if schema_hint:
        full_system = (
            f"{system}\n\n"
            f"You MUST reply with ONLY a single JSON object matching this "
            f"shape (no prose, no markdown fences):\n{schema_hint}"
        )
    payload = json.dumps(
        {"system": full_system, "user": user, "max_tokens": max_tokens}
    ).encode("utf-8")

    try:
        proc = subprocess.run(
            [_fm_binary()],
            input=payload,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise LLMError(f"fm timed out after {timeout}s")

    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        # The Swift helper prefixes errors with "ERROR: <kind>: <msg>".
        if "unavailable" in err:
            raise UnavailableError(
                "Apple Intelligence model is not ready. Enable it in "
                "System Settings → Apple Intelligence & Siri, wait for "
                "the on-device model to finish downloading, then retry. "
                f"(detail: {err})"
            )
        raise LLMError(err or f"fm exited {proc.returncode}")

    raw = proc.stdout.decode("utf-8", errors="replace")
    try:
        return _parse_json_lenient(raw)
    except ValueError as e:
        raise LLMError(
            f"model did not return valid JSON: {e}. "
            f"First 200 chars: {raw[:200]!r}"
        )
