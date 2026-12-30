"""Mask things that must not be shown. Applied when text is read, so nothing later can print the original."""

from __future__ import annotations

import re
from pathlib import Path

PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S),
    re.compile(r"\b(?:sk|pk|rk)[-_][A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:gh[pousr]_|github_pat_|glpat-|hf_|npm_|xox[a-z]-|AIza)[A-Za-z0-9_-]{10,}"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]*)?"),
    re.compile(r"\b[0-9a-fA-F]{32,}\b"),
    # Tried only where a word starts. Tried at every letter, a long line without digits took minutes.
    re.compile(r"(?<![A-Za-z0-9+_-])(?=[A-Za-z0-9+_-]*[0-9])(?=[A-Za-z0-9+_-]*[a-z])(?=[A-Za-z0-9+_-]*[A-Z])[A-Za-z0-9+_-]{32,}={0,2}"),
    re.compile(r"(?<=hooks\.slack\.com/services/)[^\s\"']+|(?<=/api/webhooks/)[^\s\"']+"),
]
VALUE = r"(\"[^\"\n]+\"|'[^'\n]+'|[^\s\"',;]+)"
# The name of the secret is kept, the value is masked.
NAMED = re.compile(
    r"((?:password|passwd|passphrase|pwd|secret|token|(?:api|access|secret|private)[_-]?key|비밀번호|비번|암호|토큰)[\"']?\s*(?:=|:|\bis\b|은|는)\s*)" + VALUE,
    re.I,
)
# DB_PASS=, STRIPE_KEY= and the like, in capitals only, because "key" alone is an ordinary word.
SETTING = re.compile(r"\b([A-Z0-9_]*(?:KEY|PASS|PASSWORD|PW|PAT|SECRET|TOKEN|CREDENTIALS?)\s*=\s*)" + VALUE)
FLAG = re.compile(r"(--?(?:password|passphrase|token|secret|api-?key)[= ]\s*)(\"[^\"]*\"|'[^']*'|\S+)", re.I)
SPOKEN = re.compile(r"((?:password|passwd|비밀번호|비번|암호)\s+)(?=\S*\d)[^\s\"',;]{6,}", re.I)  # "the password hunter22"
USER = re.compile(r"((?:^|\s)(?:-u|--user)[= ]\s*[\"']?[^\s:\"']+:)[^\s\"']+")  # curl -u name:password
DATABASE = re.compile(r"(\b(?:mysql|mysqldump|mariadb|sshpass)\b[^\n;|&]*?\s-p\s?)[^\s\"']+")
QUERY = re.compile(r"([?&](?:key|sig|signature|auth|code)=)[^&\s\"']+", re.I)
BEARER = re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}", re.I)
URL_LOGIN = re.compile(r"((?<![a-z0-9+.-])[a-z][a-z0-9+.-]*://)[^\s/@]+@", re.I)
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def mask(text: str) -> str:
    text = text.encode("utf-8", "replace").decode("utf-8")  # half of a cut emoji cannot be printed or written
    text = BEARER.sub(r"\1 [masked]", text)
    for p in PATTERNS:
        text = p.sub("[masked]", text)
    text = URL_LOGIN.sub(r"\1[masked]@", text)
    for p in (FLAG, NAMED, SETTING, SPOKEN, USER, DATABASE, QUERY):
        text = p.sub(r"\1[masked]", text)
    text = EMAIL.sub("[email]", text)
    home = str(Path.home())
    if len(home) > 3:
        text = text.replace(home, "~")
    return re.sub(r"(?:/Users|/home)/[^/\s\"']+|[A-Za-z]:\\Users\\[^\\\s\"']+", "~", text)
