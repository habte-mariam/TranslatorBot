"""Cleans and checks model output. No third-party imports."""

import re

_PROTECT = re.compile(r"```(?:\w*\n)?(.*?)```|`([^`\n]+)`|((?:https?://|www\.)[^\s*`<>]+|[\w.+-]+@[\w-]+\.[\w.-]+|@\w+)", re.S)
_PREAMBLE = re.compile(r"^\s*(?:(?:sure|certainly|of course)[!,.]?\s+)?(?:(?:here(?: is|'s|’s)[^:\n]{0,40}(?:translation|corrected (?:text|version))[^:\n]{0,20})|translation|corrected text):\s*", re.I)
_CHATTY = re.compile(r"^\s*(?:sure|certainly|of course)[!,.]\s+(?=\S)", re.I)
_ETHIOPIC = re.compile(r"[\u1200-\u139F\u2D80-\u2DDF]")
_LATIN = re.compile(r"[A-Za-z]")
_CYRILLIC = re.compile(r"[\u0400-\u04FF]")
_CJK = re.compile(r"[\u4E00-\u9FFF\u3040-\u30FF\uAC00-\uD7AF]")
_MIXED_GLUED = re.compile(
    r"[\u1200-\u137F][A-Za-z\u0400-\u04FF]|[A-Za-z\u0400-\u04FF][\u1200-\u137F]"
)
_SELF_INTRO = re.compile(r"\b(?:i am|i['’]m|my name is)\s+[A-Z]", re.I)
_TOKENS = re.compile(r"(?:https?://|www\.)\S+[\w/]|[\w.+-]+@[\w-]+(?:\.\w+)+|@\w+")


def clean_output(text: str, mode: str, source: str = "") -> str:
    kept: list[str] = []

    def hide(match):
        kept.append(next(g for g in match.groups() if g is not None).strip("\n"))
        return f"\x00{len(kept) - 1}\x00"

    out = _PROTECT.sub(hide, (text or "").strip())
    out = _PREAMBLE.sub("", out)
    if mode not in ("translate", "grammar"):
        out = _CHATTY.sub("", out)
    if "**" not in source:
        out = out.replace("**", "")
    if not re.search(r"^#{1,6} ", source, re.M):
        out = re.sub(r"^#{1,6} +", "", out, flags=re.M)
    if not re.search(r"^\* ", source, re.M):
        out = re.sub(r"^\* +", "- ", out, flags=re.M)
    out = out.replace("`", "")
    return re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m[1])], out).strip()


def _prose(text: str) -> str:
    """Text without URLs, handles, code and ALL-CAPS acronyms."""
    return re.sub(r"\b[A-Z0-9]{2,}\b", " ", _PROTECT.sub(" ", _TOKENS.sub(" ", text)))


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+", re.sub(r"(?<=\d),(?=\d{3})", "", text)))


def problem(out: str, source: str, mode: str, target: str) -> str | None:
    """Return why the output must be rejected, or None."""
    if not re.search(r"\w|[^\x00-\x7F]", out):
        return "empty"
    if _CYRILLIC.search(out) or _CJK.search(out):
        return "unexpected foreign script"
    if _MIXED_GLUED.search(out):
        return "corrupted mixed-script token"
    if "<<<INPUT>>>" in out or "<<<END INPUT>>>" in out or "\ufffd" in out:
        return "garbage"
    body = _prose(out)
    am, latin = len(_ETHIOPIC.findall(body)), len(_LATIN.findall(body))
    words = re.search(r"\b[a-z]{2,}\b", _prose(source), re.I)
    if mode == "translate" and target == "am" and words and am <= latin:
        return "not Amharic"
    if mode == "translate" and target == "en" and am > latin:
        return "not English"
    if mode == "grammar" and _ETHIOPIC.search(source) and not am:
        return "wrong script"
    if mode in ("translate", "grammar"):
        if any(t not in out for t in _TOKENS.findall(source)):
            return "lost link or username"
        new, old = _numbers(out), _numbers(source)
        if old - new:
            return "lost number"
        if any(len(n) == 4 for n in new - old):
            return "added year"
    if "እባቴ" in out and _SELF_INTRO.search(source):
        return "self-introduction error"
    return None


def split_message(text: str, limit: int = 4096) -> list[str]:
    """Split by Telegram's length (emoji count as 2), preferring line or word breaks."""
    parts = []
    while text:
        used = end = 0
        for char in text:
            used += 2 if ord(char) > 0xFFFF else 1
            if used > limit:
                break
            end += 1
        if end < len(text):
            cut = max(text.rfind("\n", 0, end), text.rfind(" ", 0, end))
            if cut > end // 2:
                end = cut + 1
        if text[:end].strip():
            parts.append(text[:end])
        text = text[end:]
    return parts
