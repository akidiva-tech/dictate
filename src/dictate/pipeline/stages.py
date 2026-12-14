"""Deterministic cleanup stages 1 to 5 as pure functions (text in, text out, no I/O).

Design rule for every stage: when unsure, leave the text alone. Leaving a filler word in
is a small annoyance; deleting a word the speaker meant is a bug they will not notice
until it is sent.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

# ---------------------------------------------------------------------------
# Stage 1: spoken punctuation commands
# ---------------------------------------------------------------------------

_TRAILING_PUNCT = ",.;:!?"


def _core(token: str) -> str:
    """Lower-cased token without surrounding punctuation (keeps inner apostrophes)."""
    return re.sub(r"^[^\w']+|[^\w']+$", "", token).lower()


# phrase -> (text, attach_left, attach_right)
_Piece = tuple[str, bool, bool]
_COMMANDS: dict[tuple[str, ...], _Piece] = {
    ("new", "line"): ("\n", True, True),
    ("new", "paragraph"): ("\n\n", True, True),
    ("period",): (".", True, False),
    ("comma",): (",", True, False),
    ("question", "mark"): ("?", True, False),
    ("exclamation", "mark"): ("!", True, False),
    ("exclamation", "point"): ("!", True, False),
    ("colon",): (":", True, False),
    ("semicolon",): (";", True, False),
    ("ellipsis",): ("...", True, False),
    ("open", "parenthesis"): ("(", False, True),
    ("close", "parenthesis"): (")", True, False),
    ("open", "bracket"): ("[", False, True),
    ("close", "bracket"): ("]", True, False),
    ("open", "brace"): ("{", False, True),
    ("close", "brace"): ("}", True, False),
    ("end", "quote"): ('"', True, False),
    ("quote",): ('"', False, True),
    ("apostrophe",): ("'", True, True),
    ("hyphen",): ("-", True, True),
    ("dash",): ("-", False, False),
    ("bullet",): ("•", False, False),
}
_MAX_PHRASE_WORDS = max(len(key) for key in _COMMANDS)


def spoken_punctuation(text: str) -> str:
    """Turn "hello comma world new line" into "hello, world\\n"."""
    tokens = text.split()
    pieces: list[_Piece] = []
    index = 0
    while index < len(tokens):
        matched = False
        for length in range(min(_MAX_PHRASE_WORDS, len(tokens) - index), 0, -1):
            phrase = tuple(_core(token) for token in tokens[index : index + length])
            if phrase in _COMMANDS:
                pieces.append(_COMMANDS[phrase])
                index += length
                matched = True
                break
        if matched:
            continue
        word = tokens[index]
        core = _core(word)
        following = tokens[index + 1] if index + 1 < len(tokens) else None
        if following is not None and core in {"cap", "capitalize"}:
            pieces.append((following.capitalize(), False, False))
            index += 2
        elif following is not None and core == "all" and _core(following) == "caps":
            target = tokens[index + 2] if index + 2 < len(tokens) else None
            if target is not None:
                pieces.append((target.upper(), False, False))
                index += 3
            else:
                pieces.append((word, False, False))
                index += 1
        else:
            pieces.append((word, False, False))
            index += 1
    return _join_pieces(pieces)


def _join_pieces(pieces: list[_Piece]) -> str:
    out: list[str] = []
    previous_attaches_right = True  # nothing before the first piece, so no leading space
    for text, attach_left, attach_right in pieces:
        if out and not previous_attaches_right and not attach_left:
            out.append(" ")
        out.append(text)
        previous_attaches_right = attach_right
    return "".join(out).strip(" ")


# ---------------------------------------------------------------------------
# Stage 2: filler removal
# ---------------------------------------------------------------------------

# "like" after one of these is a verb or comparison ("I like", "looks like", "feels like").
_KEEP_AFTER = frozenset(
    "i you we they he she it who to would do does did don't doesn't didn't can't won't "
    "looks look looked looking feels feel felt sounds sound seems seem tastes taste smells smell "
    "something nothing anything everything someone anyone just much more such what exactly "
    "is was are were be been a the".split()
)
# "like" before one of these starts an object or comparison ("like this", "like I said").
_KEEP_BEFORE = frozenset(
    "this that these those it to a an the you me him her them us my your his our their "
    "what how when where who which i we they he she any some".split()
)
_YOU_KNOW_KEEP_AFTER = frozenset(
    "as if do did does don't didn't doesn't that what how i we they he she it who would could "
    "should can will when before unless whether if".split()
)
_YOU_KNOW_KEEP_BEFORE = frozenset(
    "what how that where who when why if whether the about this it him her them me i we they "
    "my your".split()
)


def remove_fillers(text: str, filler_words: Iterable[str] = ("um", "uh", "ah", "er")) -> str:
    """Drop hesitation sounds, and "like" / "you know" only where they are hedges."""
    fillers = frozenset(word.lower() for word in filler_words)
    # WHY per line: rejoining tokens with spaces would flatten the newlines that stage 1 made.
    return "\n".join(_remove_fillers_in_line(line, fillers) for line in text.split("\n"))


def _remove_fillers_in_line(line: str, fillers: frozenset[str]) -> str:
    tokens = line.split()
    kept: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        core = _core(token)
        previous = kept[-1] if kept else None
        previous_core = _core(previous) if previous else ""
        next_core = _core(tokens[index + 1]) if index + 1 < len(tokens) else ""

        if core in fillers:
            _carry_sentence_end(kept, token)
            index += 1
            continue

        if core == "like" and _like_is_filler(token, previous, previous_core, next_core):
            index += 1
            continue

        if core == "you" and next_core == "know":
            know = tokens[index + 1]
            after_core = _core(tokens[index + 2]) if index + 2 < len(tokens) else ""
            if _you_know_is_filler(token, know, previous, previous_core, after_core):
                _carry_sentence_end(kept, know)
                index += 2
                continue

        kept.append(token)
        index += 1
    return " ".join(kept)


def _carry_sentence_end(kept: list[str], removed: str) -> None:
    """If the removed token ended a sentence ("... uh."), keep that mark on the word before."""
    if kept and removed[-1:] in ".!?" and kept[-1][-1:] not in _TRAILING_PUNCT:
        kept[-1] += removed[-1]


def _like_is_filler(token: str, previous: str | None, previous_core: str, next_core: str) -> bool:
    comma_delimited = token.endswith(",") or (previous is not None and previous.endswith(","))
    if comma_delimited:
        return True
    if previous is None or not next_core:
        return False  # first or last word: too ambiguous ("like this", "looks like")
    return previous_core not in _KEEP_AFTER and next_core not in _KEEP_BEFORE


def _you_know_is_filler(
    you: str, know: str, previous: str | None, previous_core: str, after_core: str
) -> bool:
    if know.endswith(",") or (previous is not None and previous.endswith(",")):
        return True
    if previous is None or not after_core:
        return False  # "you know what I mean" at the start is a real clause
    return previous_core not in _YOU_KNOW_KEEP_AFTER and after_core not in _YOU_KNOW_KEEP_BEFORE


# ---------------------------------------------------------------------------
# Stage 3: self-corrections
# ---------------------------------------------------------------------------

_SCRATCH = re.compile(r"\bscratch that\b[,.]?\s*", re.IGNORECASE)
_I_MEAN = re.compile(r",?\s*\bI mean\b,?\s+", re.IGNORECASE)
_ACTUALLY_MAKE_IT = re.compile(r"(\S+?),?\s+actually make it\s+([^\s.!?,]+)", re.IGNORECASE)
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+|\n+")


def _split_last_sentence(prefix: str) -> tuple[str, str]:
    """Split ``prefix`` into (everything before the last sentence, the last sentence)."""
    end = 0
    for match in _SENTENCE_BOUNDARY.finditer(prefix):
        end = match.end()
    return prefix[:end], prefix[end:]


def apply_self_corrections(text: str) -> str:
    """Handle "scratch that", "X I mean Y" and "X actually make it Y" when unambiguous."""
    text = _apply_scratch_that(text)
    text = _apply_i_mean(text)
    text = _ACTUALLY_MAKE_IT.sub(lambda m: m.group(2), text)
    return text.strip()


def _apply_scratch_that(text: str) -> str:
    while match := _SCRATCH.search(text):
        prefix, suffix = text[: match.start()], text[match.end() :]
        head, clause = _split_last_sentence(prefix)
        if not clause.strip():
            # "Send it. Scratch that." means the sentence before, so drop that one instead.
            head, clause = _split_last_sentence(prefix.rstrip().rstrip(".!?").rstrip())
        text = head + suffix
    return text


def _apply_i_mean(text: str) -> str:
    """ "I want to go I mean I want to stay" -> "I want to stay".

    "I mean" is also ordinary speech ("I mean it"), so it only counts as a correction when
    the words after it restart the clause: they begin with the same word the clause began with.
    """
    search_from = 0
    while match := _I_MEAN.search(text, search_from):
        prefix, suffix = text[: match.start()], text[match.end() :]
        head, clause = _split_last_sentence(prefix)
        clause_words, suffix_words = clause.split(), suffix.split()
        if clause_words and suffix_words and _core(clause_words[0]) == _core(suffix_words[0]):
            text = head + suffix
            search_from = len(head)
        else:
            search_from = match.end()
    return text


# ---------------------------------------------------------------------------
# Stage 4: inverse text normalization ("four thirty" -> "4:30", "twenty dollars" -> "$20")
# ---------------------------------------------------------------------------

_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}  # fmt: skip
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}  # fmt: skip
_NUMBER_WORD = "|".join(sorted([*_UNITS, *_TENS, "hundred", "thousand"], key=len, reverse=True))
_NUMBER_PHRASE = rf"(?:\b(?:{_NUMBER_WORD})\b(?:[\s-]+(?:and\s+)?\b(?:{_NUMBER_WORD})\b)*)"
_MONEY_OR_PERCENT = re.compile(
    rf"(?P<num>{_NUMBER_PHRASE}|\d+(?:\.\d+)?)\s+(?P<unit>dollars?|percent)\b", re.IGNORECASE
)
_HOUR = "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
_TIME_MINUTES = re.compile(
    rf"\b(?P<hour>{_HOUR})\s+(?P<minutes>fifteen|thirty|forty[\s-]five)(?![\w-])", re.IGNORECASE
)
_TIME_OCLOCK = re.compile(rf"\b(?P<hour>{_HOUR})\s+o[’']clock\b", re.IGNORECASE)
_MINUTES = {"fifteen": "15", "thirty": "30", "forty five": "45"}


def parse_number_words(phrase: str) -> int | None:
    """ "twenty five" -> 25, "two hundred" -> 200, "one thousand five hundred" -> 1500."""
    total = current = 0
    words = re.split(r"[\s-]+", phrase.strip().lower())
    for word in words:
        if word == "and":
            continue
        if word in _UNITS:
            current += _UNITS[word]
        elif word in _TENS:
            current += _TENS[word]
        elif word == "hundred":
            current = (current or 1) * 100
        elif word == "thousand":
            total += (current or 1) * 1000
            current = 0
        else:
            return None
    return total + current


def normalize_numbers(text: str) -> str:
    def money_or_percent(match: re.Match[str]) -> str:
        raw = match.group("num")
        value: int | float | None
        if raw[0].isdigit():
            value = float(raw) if "." in raw else int(raw)
        else:
            value = parse_number_words(raw)
        if value is None:
            return match.group(0)
        shown = f"{value:,}" if isinstance(value, int) else f"{value:,.2f}"
        return f"${shown}" if match.group("unit").lower().startswith("dollar") else f"{value}%"

    def time_minutes(match: re.Match[str]) -> str:
        hour = _UNITS[match.group("hour").lower()]
        minutes = _MINUTES[re.sub(r"[\s-]+", " ", match.group("minutes").lower())]
        return f"{hour}:{minutes}"

    def time_oclock(match: re.Match[str]) -> str:
        return f"{_UNITS[match.group('hour').lower()]}:00"

    text = _MONEY_OR_PERCENT.sub(money_or_percent, text)
    text = _TIME_MINUTES.sub(time_minutes, text)
    return _TIME_OCLOCK.sub(time_oclock, text)


# ---------------------------------------------------------------------------
# Stage 5: capitalization and sentence punctuation
# ---------------------------------------------------------------------------

_SENTENCE_START = re.compile(r"(^|[.!?]\s+|\n+)([a-z])")
# A full stop after one of these does not end a sentence ("i.e. this", "Dr. smith").
_ABBREVIATIONS = ("i.e", "e.g", "etc", "vs", "mr", "mrs", "ms", "dr", "prof", "st", "approx")
_LONE_I = re.compile(r"\bi\b(?!\.)")
_ENDS_SENTENCE = re.compile(r"[.!?…:;][\"')\]]*$")


def capitalize_and_punctuate(text: str) -> str:
    text = text.strip()
    if not text:
        return text
    text = _LONE_I.sub("I", text)

    def capitalize(match: re.Match[str]) -> str:
        before = text[: match.start()].lower()
        if match.group(1).startswith(".") and before.endswith(_ABBREVIATIONS):
            return match.group(0)
        return match.group(1) + match.group(2).upper()

    text = _SENTENCE_START.sub(capitalize, text)
    if not _ENDS_SENTENCE.search(text):
        text += "."
    return text


Stage = Callable[[str], str]
