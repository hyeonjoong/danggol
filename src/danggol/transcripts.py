"""Read Claude Code session files and keep only what the person wrote."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from .secrets import mask
from .shell import Step, steps

PASTED = re.compile(r"<pasted_content\b[^>]*>(.*?)</pasted_content\b[^>]*>", re.S)
# Wrappers that Claude Code or its host puts around text no one typed.
WRAPPERS = (
    "task-notification|system-reminder|local-command-[a-z]+|command-(?:name|message|args|contents)|bash-(?:input|stdout|stderr)|scheduled-task|"
    "teammate-message|cross-session-message|agent-message|user-prompt-submit-hook|ide_[a-z_]+|uploaded_files|artifact-[a-z-]+|new-diagnostics"
)
WRAPPED = re.compile(rf"<({WRAPPERS})\b[^>]*>.*?</\1>", re.S)
STARTS_WRAPPED = re.compile(rf"\s*<(?:{WRAPPERS})\b")
NOT_REQUESTS = re.compile(r"\s*(?:\[Request interrupted|This session is being continued from a previous conversation|Caveat: The messages below)")
COMMAND = re.compile(r"<command-name>\s*/?([\w:.-]+)\s*</command-name>")


@dataclass
class Message:
    session: str
    project: str
    at: datetime | None
    text: str
    pasted: list[str]
    after_reply: bool  # the agent had already answered something in this session
    did: list[Step] = field(default_factory=list)  # shell steps the agent ran before the next message
    tools: list[str] = field(default_factory=list)

    @property
    def day(self) -> str:
        return self.at.astimezone().date().isoformat() if self.at else ""


@dataclass
class History:
    messages: list[Message] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)  # reason: how many
    used: Counter = field(default_factory=Counter)  # skill or command name: how often it ran
    folders: set[str] = field(default_factory=set)
    files: int = 0
    unreadable_lines: int = 0

    @property
    def sessions(self) -> int:
        return len({m.session for m in self.messages})


def _text(record: dict) -> str | None:
    """The text of a user record, or None when it carries a tool result."""
    content = (record.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(isinstance(x, dict) and x.get("type") == "tool_result" for x in content):
            return None
        content = "\n".join(str(x.get("text", "")) for x in content if isinstance(x, dict) and x.get("type") == "text")
    return content if isinstance(content, str) else None


def why_not_typed(d: dict, text: str, session_marks_origin: bool) -> str:
    """Empty when the person typed this. Otherwise the reason it does not count."""
    kind = d["origin"].get("kind") if isinstance(d.get("origin"), dict) else None
    if d.get("isSidechain") or d.get("agentId"):
        return "subagent prompts"
    if str(d.get("entrypoint", "")).startswith("sdk"):
        return "automated runs"
    if STARTS_WRAPPED.match(text):
        if re.match(r"\s*<scheduled-task", text):
            return "scheduled runs"
        return "command wrappers" if re.match(r"\s*<(?:command|local-command|bash)-", text) else "system text"
    if d.get("turnOrigin") in ("sdk", "scheduled"):
        return "automated runs" if d["turnOrigin"] == "sdk" else "scheduled runs"
    if d.get("isMeta") or d.get("isCompactSummary") or d.get("hostSaysNotTyped") or d.get("mayNotBeTyped") or NOT_REQUESTS.match(text):
        return "system text"
    if kind not in (None, "human") or d.get("turnOrigin") not in (None, "human") or d.get("promptSource") == "system":
        return "system text"
    if kind is None and session_marks_origin:
        return "not marked as typed"  # this version marks what a person typed, and this is not marked
    return ""


def _time(value: object) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return t if t.tzinfo else t.astimezone()
    except ValueError:
        return None


def _queued(d: dict) -> dict | None:
    """A message typed while the agent was at work is stored as an attachment. Here it becomes a user record."""
    a = d.get("attachment")
    if not isinstance(a, dict) or a.get("type") != "queued_command" or a.get("commandMode") != "prompt":
        return None
    return d | {"type": "user", "queued": True, "message": {"content": a.get("prompt")}, "origin": a.get("origin"), "isMeta": d.get("isMeta") or a.get("isMeta")}


def _records(file: Path, history: History) -> list[dict]:
    out = []
    with file.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except ValueError:
                history.unreadable_lines += 1
                continue
            if isinstance(d, dict) and d.get("type") == "attachment":
                d = _queued(d)
            if isinstance(d, dict) and d.get("type") in ("user", "assistant") and isinstance(d.get("message"), dict):
                out.append(d)
    return out


def read(projects: Path, days: int | None = None, project: str = "", now: datetime | None = None) -> History:
    """Read every session below a folder. Subagent files sit one level deeper and are left out."""
    h = History()
    since = (now or datetime.now().astimezone()) - timedelta(days=days) if days else None
    seen: set[str] = set()  # a resumed or forked session repeats old records
    project = unicodedata.normalize("NFC", project).lower()
    for file in sorted(projects.glob("*/*.jsonl")):
        # Claude Code turns every other character of a path into a hyphen: my_shop is kept as my-shop.
        if re.sub(r"[^a-z0-9]", "-", project) not in re.sub(r"[^a-z0-9]", "-", file.parent.name.lower()):
            continue
        try:
            records = _records(file, h)
        except OSError:
            h.skipped["files that could not be opened"] += 1
            continue
        if not project.isascii() and not any(project in unicodedata.normalize("NFC", str(d.get("cwd", ""))).lower() for d in records):
            continue  # the folder name has only hyphens for these letters
        h.files += 1
        marks = any(isinstance(d.get("origin"), dict) and d["origin"].get("kind") == "human" for d in records)
        current: Message | None = None
        replied = False
        for d in records:
            at = _time(d.get("timestamp"))
            if d["type"] == "assistant":
                replied = True
                uid = str(d.get("uuid", ""))
                if d.get("isSidechain") or (uid and uid in seen) or (since and at and at < since):
                    continue
                seen.add(uid)
                content = (d.get("message") or {}).get("content")
                for x in content if isinstance(content, list) else []:
                    if not isinstance(x, dict) or x.get("type") != "tool_use":
                        continue
                    given = x.get("input") if isinstance(x.get("input"), dict) else {}
                    if x.get("name") == "Skill":
                        h.used[str(given.get("skill", "")).lstrip("/")] += 1
                    if current is None:
                        continue
                    current.tools.append(str(x.get("name")))
                    if x.get("name") == "Bash":
                        current.did += steps(mask(str(given.get("command", ""))))
                continue
            text = _text(d)
            if text is None or not text.strip():
                continue
            # Without a time, the same words twice are two requests.
            marks_of_this = {str(x) for x in (d.get("uuid"), at and f"{d['timestamp']}|{text}") if x}
            if marks_of_this & seen:
                continue
            seen |= marks_of_this
            if since and at and at < since:
                continue
            if name := COMMAND.search(text):
                h.used[name[1]] += 1
            reason = why_not_typed(d, text, marks)
            if reason:
                h.skipped[reason] += 1
                if reason != "system text":
                    current = None  # what follows was not done for the last request
                continue
            pasted = [mask(p.strip()) for p in PASTED.findall(text) if p.strip()]
            text = mask(WRAPPED.sub("\n", PASTED.sub("\n", text)).strip())
            if not text and not pasted:
                h.skipped["system text"] += 1
                continue
            if d.get("cwd"):
                h.folders.add(str(d["cwd"]))
            message = Message(str(d.get("sessionId") or file.stem), file.parent.name, at, text, pasted, replied)
            h.messages.append(message)
            if current is None or not d.get("queued"):
                current = message  # work that was under way still belongs to the request before
    h.messages.sort(key=lambda m: (m.at.timestamp() if m.at else 0, m.session))
    return h
