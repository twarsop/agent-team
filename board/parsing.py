#!/usr/bin/env python3
"""Reading agents' briefs, replies and transcripts. Shared by the hook and the board.

Agents don't always format things exactly as asked (a bold VERDICT, "PASSED",
a brief for two units), so these parsers are deliberately forgiving.
Standard library only; Python 3.8+.
"""
import json
import os
import re

# Characters that markdown or a list may put around a label: bullets, quotes, headings, bold.
_DECOR = r"[\s>#*_`\-•|]*"
_SEP = r"[*_`\s]*[:\-—–=][*_`\s]*"

VERDICT_RE = re.compile(
    rf"^{_DECOR}(?:final\s+|unit\s+)?(verdict|result|status){_SEP}(passed|pass|failed|fail|done|blocked)\b",
    re.I | re.M)
BARE_VERDICT_RE = re.compile(r"^[\s>#*_`]*(pass|fail)[\s*_`.!]*$", re.I | re.M)
UNIT_LINE_RE = re.compile(rf"^{_DECOR}units?{_SEP}(.+)$", re.I | re.M)
UNIT_ID_RE = re.compile(r"\b(U\d+(?:-fix\d+)?|FINAL)\b", re.I)
ISSUE_RE = re.compile(r"^\s*[-*]\s*\[(blocker|major|minor)\]", re.I | re.M)


def parse_verdict(text):
    """PASS, FAIL, DONE or BLOCKED from an agent's reply, or None."""
    m = VERDICT_RE.search(text or "")
    if m:
        v = m.group(2).upper()
        return {"PASSED": "PASS", "FAILED": "FAIL"}.get(v, v)
    m = BARE_VERDICT_RE.search(text or "")
    return m.group(1).upper() if m else None


def _norm(uid):
    return "FINAL" if uid.upper() == "FINAL" else "U" + uid[1:]


def parse_units(prompt, description=None):
    """The units a brief is for, from its `Unit: U3` (or `Units: U2, U3`) line,
    falling back to unit ids in the description."""
    m = UNIT_LINE_RE.search(prompt or "")
    if m:
        ids = [_norm(u) for u in UNIT_ID_RE.findall(m.group(1))]
        if ids:
            return list(dict.fromkeys(ids))
    ids = [_norm(u) for u in UNIT_ID_RE.findall(description or "")]
    return list(dict.fromkeys(ids))


def parse_issues(text):
    """A review's findings counted by severity, from lines like `- [major] file:line ...`."""
    counts = {}
    for m in ISSUE_RE.finditer(text or ""):
        sev = m.group(1).lower()
        counts[sev] = counts.get(sev, 0) + 1
    return counts or None


def _message_text(msg):
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return ""


def transcript_texts(path):
    """(first user message, last assistant text) from an agent's transcript: its brief
    and its final reply. Either may be ''."""
    if not path or not os.path.isfile(path):
        return "", ""
    first_user, last_reply = "", ""
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            text = _message_text(rec.get("message"))
            if rec.get("type") == "user" and not first_user and text.strip():
                first_user = text
            elif rec.get("type") == "assistant" and text.strip():
                last_reply = text
    return first_user, last_reply
