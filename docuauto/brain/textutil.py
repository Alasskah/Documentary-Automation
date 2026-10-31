"""Plain text helpers behind the mechanical fact-checks."""

from __future__ import annotations

import json
import re
from typing import Any, List, Set, Tuple

from ..errors import BrainError

_TRANSLATE = str.maketrans({
    "“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-",
    " ": " ", "…": "...",
})
MIN_QUOTE_CHARS = 12
MAX_QUOTE_CHARS = 400

HEDGE_RE = re.compile(
    r"\b(may|might|could|perhaps|possibly|probably|likely|unclear|unknown|unproven|unconfirmed|"
    r"theor\w+|suggest\w*|speculat\w+|hypothes\w+|rumou?r\w*|legend|"
    r"some (?:historians|researchers|scholars|believe|say|argue|claim)|it is possible|"
    r"no one (?:knows|can say)|never (?:been )?(?:proven|confirmed|explained|found)|"
    r"remains? (?:a )?(?:mystery|unclear|unknown|unexplained)|according to (?:one|some)|"
    r"one (?:theory|explanation|possibility|view)|if )\b", re.I)
CONTRAST_RE = re.compile(
    r"\b(but|however|yet|while|whereas|others|another (?:account|version|theory|view)|disputed?|"
    r"dispute\w*|contradict\w*|competing|conflicting|disagree\w*|some (?:say|claim|accounts)|"
    r"according to (?:one|another|other|some)|not everyone|differ\w*)\b", re.I)
CLICHES = (
    "in this video", "let's dive", "lets dive", "buckle up", "without further ado", "join us",
    "delve", "tapestry", "little did they know", "a testament to", "in the annals of",
    "stay tuned", "don't forget to", "hit that", "welcome back",
)
_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_QUOTED_RE = re.compile(r'"([^"]{12,})"')


def normalize(text: str) -> str:
    text = text.translate(_TRANSLATE).lower()
    return re.sub(r"\s+", " ", text).strip()


def quote_in_text(quote: str, text: str) -> bool:
    """True if `quote` appears in `text` (ignoring case, spacing and curly quotes).

    A quote with '...' is split into pieces that must all appear, in order.
    This proves the words exist in the source. It does NOT prove they mean what a
    claim says; the report states that limit.
    """
    norm_text = normalize(text)
    pieces = [p.strip(" .\"'") for p in normalize(quote).split("...")]
    pieces = [p for p in pieces if p]
    if not pieces or sum(len(p) for p in pieces) < MIN_QUOTE_CHARS:
        return False
    position = 0
    for piece in pieces:
        found = norm_text.find(piece, position)
        if found < 0:
            return False
        position = found + len(piece)
    return True


def numbers_in(text: str) -> Set[str]:
    return {m.replace(",", "").rstrip(".") for m in _NUMBER_RE.findall(text)}


_UNITS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_TEENS = {"eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
          "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_MAGNITUDES = {"hundred": 100, "thousand": 1000, "million": 1_000_000, "billion": 1_000_000_000}
_ONES_FOR_COMPOUND = {"one": 1, **_UNITS}
_WORD_NUMBER_RE = re.compile(
    r"\b(?:(" + "|".join(_TENS) + r")(?:[- ](" + "|".join(_ONES_FOR_COMPOUND) + r"))?"
    r"|(" + "|".join(list(_TEENS) + list(_UNITS) + list(_MAGNITUDES)) + r"))\b", re.I)


def number_words_in(text: str) -> Tuple[Set[str], Set[str]]:
    """Spelled-out numbers as digit strings: (large 11+, small 2-10). The word 'one' is ignored on purpose
    (it is far too common in ordinary prose: 'no one', 'one of')."""
    large: Set[str] = set()
    small: Set[str] = set()
    for m in _WORD_NUMBER_RE.finditer(text.lower()):
        if m.group(1):
            value = _TENS[m.group(1)] + (_ONES_FOR_COMPOUND[m.group(2)] if m.group(2) else 0)
        else:
            word = m.group(3)
            value = _TEENS.get(word) or _UNITS.get(word) or _MAGNITUDES[word]
        (small if value <= 10 else large).add(str(value))
    return large, small


def quoted_passages(text: str) -> List[str]:
    return [m for m in _QUOTED_RE.findall(text.translate(_TRANSLATE))]


def word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9'’-]+", text))


def find_cliches(text: str) -> List[str]:
    low = text.lower().replace("’", "'")
    return [c for c in CLICHES if c in low]


def parse_json_reply(text: str) -> Any:
    """Parse a model reply that should be JSON (tolerates ```json fences)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise BrainError(f"The AI reply was not valid JSON ({exc.msg} at character {exc.pos}).") from None
