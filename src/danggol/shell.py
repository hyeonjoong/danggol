"""Turn a shell command into plain steps, so the same work in two sessions looks the same."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass

# Looking around is not work that a script would replace.
LOOKING = set("ls cat head tail cd pwd echo printf grep rg egrep find wc sed awk which file stat tree less more sort uniq cut tr true false test [ sleep date env export set source . type jq diff open du df ps".split())
BLOCKS = set("for while until if case function select { ( then do done fi else esac !".split())
# Programs whose next word says what they do.
SUBCOMMANDS = set("git gh npm pnpm yarn npx uv pip pip3 cargo go docker kubectl make brew poetry terraform vercel aws gcloud conda bun deno rails claude".split())
REDIRECT = r"&?[<>]+[&|]?"
ENDS = {"&&", "||", ";", "|", "&", ";;", "|&", "\n"}


DELETES = re.compile(
    r"^(?:rm|rmdir|unlink|shred|dd|mkfs\S*|truncate|del|kill|pkill|killall)(?=\s|$)"
    r"|^git (?:.* )?(?:clean|reset|restore|rebase|filter-branch|filter-repo|checkout (?:.* )?(?:--|\.)|branch (?:.* )?-D|stash (?:drop|clear)|push (?:.* )?(?:-d|:\S+|\+\S+|--mirror|--prune)|commit .*--amend)(?=\s|$)"
    r"|^(?:git|ln|mv|cp) (?:.* )?-[a-zA-Z]*f(?=\s|$)|\bterraform (?:.* )?apply(?=\s|$)|\bdelete from\b|\btruncate table\b|(?:^| )--hard(?=\s|$)"
    r"|(?:^|[ :_/-])(?:delete|destroy|drop|prune|purge|wipe|clean|uninstall|unpublish|terminate|remove|(?<!--)rm|rmi|force|overwrite)(?=$|[ :=_-])",
    re.I,
)
SENDS = re.compile(
    r"^git (?:.* )?push(?=\s|$)|^\S+ (?:\S+ ){0,2}(?:publish|deploy|upload)\b|^gh \w+ (?:create|edit|comment|close|merge|upload)\b|^gh api .*(?:-X|--method|-f|-F)(?=\s|$)"
    r"|^(?:ssh|scp|rsync|mail|sendmail)(?=\s|$)|^curl .*(?:-X|--request|-d|--data\S*|-F|-T)(?=\s|$)",
    re.I,
)


def danger(words: tuple[str, ...]) -> str:
    """What a person must know before running this again, or an empty text. Known names only."""
    line = " ".join([re.split(r"[/\\]", words[0])[-1], *words[1:]])
    if re.match(r"git (?:.* )?commit ", line) and "--amend" not in words:
        return ""  # the message may hold any word
    if DELETES.search(line):
        return "can delete, stop or overwrite things"
    return "sends something out or changes something shared" if SENDS.search(line) else ""


@dataclass(frozen=True)
class Step:
    key: str  # what two sessions are compared by
    words: tuple[str, ...]  # the command as it was


def _key(words: list[str]) -> str:
    prog = re.split(r"[/\\]", words[0])[-1]
    prog = "python" if re.fullmatch(r"python[\d.]*(?:\.exe)?", prog) else prog
    rest = words[1:]
    if prog == "python":
        if "-m" in rest[:3] and rest.index("-m") + 1 < len(rest):
            return "python -m " + rest[rest.index("-m") + 1]
        script = next((w for w in rest if w.endswith(".py")), "")
        return f"python {re.split(r'[/]', script)[-1]}".strip()
    if prog in SUBCOMMANDS:
        i = 0
        while i < len(rest) and rest[i].startswith("-"):
            i += 2 if rest[i] in ("-C", "-c", "--prefix") else 1  # git -C folder status
        sub = rest[i : i + 1]
        if sub == ["run"] or prog in ("gh", "docker", "aws", "gcloud") and len(rest) > i + 1 and not rest[i + 1].startswith("-"):
            sub = rest[i : i + 2]
        return " ".join([prog, *sub])
    return prog


def _one_line(command: str) -> str:
    """Line ends become semicolons and comments go, except inside quotes."""
    out: list[str] = []
    quote = ""
    i = 0
    while i < len(command):
        c = command[i]
        if c == "\\" and quote != "'":
            out.append(command[i : i + 2])
            i += 2
            continue
        if quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c == "#" and (not out or out[-1][-1] in " \t;&|("):
            end = command.find("\n", i)
            i = len(command) if end < 0 else end
            continue
        elif c == "\n":
            c = " ; "
        out.append(c)
        i += 1
    return "".join(out)


def steps(command: str) -> list[Step]:
    """The working commands in a shell line, in order. Loops, here-documents and unreadable lines give nothing."""
    if "<<" in command:
        return []
    try:
        lex = shlex.shlex(_one_line(command.replace("\r\n", "\n").replace("\\\n", " ")), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""
        words = list(lex)
    except ValueError:
        return []
    out: list[Step] = []
    part: list[str] = []
    after_pipe = False
    for w in [*words, ";"]:
        if re.fullmatch(r"[();<>|&]+", w) and w not in ENDS and not re.fullmatch(REDIRECT, w):
            return []  # subshells and the like
        if w not in ENDS:
            part.append(w)
            continue
        if part and part[0] in BLOCKS:
            return []
        cut = next((i for i, x in enumerate(part) if re.fullmatch(REDIRECT, x)), len(part))
        if cut < len(part) and cut and part[cut - 1] in ("1", "2"):
            cut -= 1
        part = part[:cut]
        while part and re.match(r"[A-Za-z_]\w*=", part[0]):
            part = part[1:]
        if part and part[0] in ("sudo", "time", "nohup", "command"):
            part = part[1:]
        if part and not after_pipe and part[0] not in LOOKING and not part[0].startswith(("$", "#", "-")):
            out.append(Step(_key(part), tuple(part)))
        after_pipe = w in ("|", "|&")
        part = []
    return out
