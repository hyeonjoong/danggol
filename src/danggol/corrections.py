"""Sentences in which a person tells the agent how to work, or that it did something wrong."""

from __future__ import annotations

import re
from dataclasses import dataclass

NO = r"(?:do not|don'?t|never|no|without|stop)"
# "don't forget to commit", "no need to wait": the word is there, the ban is not.
NOT_FORBID = r"(?! (?:forget|worr|mind|need|problem|hesitat))"
# "no emoji in commit messages" is about the text of the message.
NOT_TEXT = r"(?!\s?(?:message|title|log|histor|메시지|제목|로그))"
MA = r"\s?(?:마|말)"


@dataclass(frozen=True)
class Theme:
    key: str
    said: re.Pattern  # how people say it
    topic: re.Pattern  # words by which a rule file would mention it
    rule_en: str
    rule_ko: str


def _t(key: str, said: str, topic: str, en: str, ko: str) -> Theme:
    return Theme(key, re.compile(said, re.I), re.compile(topic, re.I), en, ko)


# Short corrections share few letters even when they mean the same ("shorter", "too long"), and none across
# languages, so the usual ones are listed. Everything else is grouped by wording.
THEMES = [
    _t("no commit or push", rf"\b{NO}\b{NOT_FORBID}(?:(?!\b(?:and|then|but)\b)[^,.;:!?]){{0,25}}\b(?:commit|push){NOT_TEXT}|(?:커밋|푸시|commit|push){NOT_TEXT}.{{0,8}}(?:하지{MA}|금지|안\s?돼)", r"\b(?:commit|push)|커밋|푸시",
       "Do not commit or push unless asked.", "요청받지 않으면 커밋하거나 푸시하지 않는다."),
    _t("answer in Korean", r"\bin korean\b|(?:한국어|한글|우리말)로(?!\s?(?:된|쓰인|쓴|작성된|나온))", r"korean|한국어|한글|우리말", "Answer in Korean.", "한국어로 답한다."),
    _t("answer in English", r"\b(?:answer|reply|respond|write|speak|say it) (?:\w+ )?in english\b|영어로\s?(?:답|말해|대답)", r"\bin english\b|영어로", "Answer in English.", "영어로 답한다."),
    _t("shorter", r"\b(?:shorter|too long|too wordy|more concise|be (?:brief|concise)|keep it (?:short|brief))\b|짧게|너무\s?길|간결하게|길게 쓰지", r"\b(?:short|concise|brief)|간결|짧게",
       "Keep answers short. Start with the conclusion.", "답은 짧게, 결론부터 쓴다."),
    _t("ask first", rf"(?<!not )(?<!n't )(?<!never )\bask (?:me )?(?:first|before)\b|\b{NO}\b{NOT_FORBID}[^,.;:!?]{{0,40}}\bwithout asking\b|먼저 물어|물어보고|(?:허락|승인) (?:없이.{{0,15}}(?:{MA}|금지|안\s?돼)|받)|확인받고",
       r"\bask\b|approval|permission|물어|허락|승인|확인받",
       "Ask before doing anything that was not requested.", "요청받지 않은 일은 먼저 물어보고 한다."),
    _t("stay in scope", r"\b(?:do not|don'?t|never|stop) (?:touch|chang|edit|modify|refactor)\w*|\bonly (?:change|edit|touch)\b|(?:건드리지|고치지|바꾸지|수정하지)" + MA + r"|만 (?:고쳐|수정해|바꿔)",
       r"\bscope\b|(?:only|not|don'?t) (?:change|edit|touch|modify)|unrelated|건드리지|범위|수정하지", "Change only what was asked for. Leave everything else as it is.", "요청한 것만 고치고 나머지는 그대로 둔다."),
    _t("do not delete", r"\b(?:do not|don'?t|never) (?:delete|remove|overwrite)\b|(?:지우지|삭제하지|덮어쓰지)" + MA, r"\b(?:delete|remove|overwrit)|지우지|삭제|덮어쓰",
       "Do not delete or overwrite files without asking.", "묻지 않고 파일을 지우거나 덮어쓰지 않는다."),
    _t("no emoji", rf"\b{NO}\b.{{0,15}}\bemojis?\b|이모지.{{0,10}}(?:쓰지|빼|금지|없이|넣지)", r"emoji|이모지", "Do not use emoji.", "이모지를 쓰지 않는다."),
    _t("do not guess", r"\b(?:do not|don'?t|never|stop) (?:guess|assum|mak(?:e|ing) (?:things |it |this )?up|invent)\w*|(?:추측하지|지어내지|짐작하지)" + MA, r"\b(?:guess|assum|invent|made up|make up|verif)|추측|지어내",
       "Do not guess. Check, or say that it was not checked.", "추측하지 않는다. 확인하거나, 확인하지 못했다고 쓴다."),
    _t("plain words", r"\b(?:simpler|plain(?:er)?|easier) (?:words|language|english|terms)\b|쉽게 (?:설명|말|써)|쉬운 말", r"plain|simple (?:words|language)|쉽게|쉬운", "Use plain words.", "쉬운 말로 쓴다."),
]
TRANSLATE = re.compile(r"translat|번역", re.I)
# A standing instruction or a complaint that no theme covers.
CUE = re.compile(
    r"^(?:no|nope|wrong|not (?:that|like|what))\b[ ,.!]|\b(?:do not|don'?t(?! worry)|never(?! mind)|must not|stop \w+ing|from now on|i (?:already )?(?:said|told you)|that'?s (?:not|wrong))\b"
    r"|하지\s?(?:마|말고|말라)|지\s?마(?:라|세요|십시오)?(?:\s|[.!]|$)|지\s?말(?:고|아|라)|금지|앞으로는|다시는|^아니(?:야|고|지|라니까)?(?:\s|[,.!])|틀렸|몇 번(?:이나|을)? 말|왜 또",
    re.I,
)
MIN, MAX = 4, 200
# Themes about the form of the result. What stands before them in a sentence is the work itself.
STYLE = {"answer in Korean", "answer in English", "shorter", "plain words"}
CLAUSE = re.compile(r"[,;:]|\s-\s|\b(?:and|but|then)\b|(?:고|되|는데|지만)(?=[\s,])")
CONDITION = re.compile(r"^\s*(?:when|if|for|after|before|while|once|unless|from|next time)\b|(?:때|때는|때도|때마다|경우|경우에|경우에는|면)\s*,?\s*$", re.I)
FILLER = set(
    "a an the and or but then so also just please no not yes ok i you we me my your it its this that these those is are be was to of again always now still can could would will should "
    "do did said say told tell answer answers reply replies respond response write speak explain make keep much more very all everything next time "
    "아니 아니야 응 네 그리고 그냥 다시 또 좀 더 항상 계속 제발 모두 전부 다 이거 그거 이건 그건 이걸 그걸 말 말은 말했잖아 "
    "답 답은 답을 답변 답변은 답변을 답변이 대답 대답은 설명 설명은 설명을 설명이 앞으로 앞으로는 이제 지금 내가 나한테 꼭".split()
)


@dataclass(frozen=True)
class Correction:
    text: str
    theme: Theme | None


def sentences(text: str) -> list[str]:
    text = re.sub(r"```.*?(?:```|\Z)", "\n", text, flags=re.S)
    out = []
    for line in text.split("\n"):
        if re.match(r"\s*(?:>|\||\$ |at |File |Traceback|[{}\[\]])", line):
            continue
        for s in re.split(r"(?<=[.!?])\s+", line):
            s = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", s).strip()
            if s:
                out.append(s)
    return out


def _themes(s: str) -> list[Theme]:
    return [t for t in THEMES if t.said.search(s) and not (t.key.startswith("answer in") and TRANSLATE.search(s))]


def _is_correction(s: str) -> bool:
    return MIN <= len(s) <= MAX and bool(_themes(s) or (CUE.search(s) and not s.endswith("?")))


def corrections(text: str) -> list[Correction]:
    """What a message says about how to work. Saying the same thing in two sentences of one message counts once."""
    by_theme: dict[str, tuple[Theme, list[str]]] = {}
    rest = []
    for s in filter(_is_correction, sentences(text)):
        themes = _themes(s)
        for t in themes:
            by_theme.setdefault(t.key, (t, []))[1].append(s)
        if not themes:
            rest.append(Correction(s, None))
    return [Correction(" ".join(said), t) for t, said in by_theme.values()] + rest


def _asks_too(s: str) -> bool:
    """Whether a sentence asks for work before it says how: "Write the release notes in Korean", "fix the lint errors, do not commit"."""
    found = [(m.start(), m[0].lower(), t.key) for t in THEMES if (m := t.said.search(s))] or [(m.start(), "", "") for m in [CUE.search(s)] if m]
    if not found:
        return False
    start, said, key = min(found)
    before = s[:start]
    if key not in STYLE and not said.startswith("without"):
        # "do not touch the other files" in Korean starts with the files, so a ban needs a clause of its own before it.
        ends = [m.end() for m in CLAUSE.finditer(before)]
        before = before[: ends[-1]] if ends else ""
    if said.startswith(("too ", "너무")) or CONDITION.search(before):
        return False
    return len([w for w in re.findall(r"\w+", before.lower()) if w not in FILLER]) >= 2


def only_corrections(text: str) -> bool:
    """True when nothing in the message is a request for work."""
    parts = sentences(text)
    return any(map(_is_correction, parts)) and all(len(s) < MIN or _is_correction(s) and not _asks_too(s) for s in parts)
