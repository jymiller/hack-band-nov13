"""Appendix A: when an excerpt supports a value. A pure module, no I/O.

The rules, in the order the appendix gives them:

A.1  `split_lines` / `split_sentences` / `is_single_sentence`
A.2  `field_value` (rules 2-5 for one sentence) and `supports` (all of rule 1-5)
A.3  `STATEMENT_PHRASES`, `NEGATING_PHRASES`
A.4  the value-format scanners (`_amounts`, `_numbers`, `_legal_names`, `_hq_cities`,
     `_person_names`)
A.5  the normalisation each scanner applies

Pages (§4): `split_page` separates the header lines from the prose; citations are taken
from the prose only. `find_claims` walks a page's prose and returns every (field, value,
excerpt) whose excerpt supports the value.

Matching of the company's name, its domain and every phrase is case-insensitive and
whole-word: the characters directly before and after a match are not letters or digits
(`str.isalnum`, or a combining mark, which belongs to the letter before it).
Whitespace is `str.isspace`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
import unicodedata
from fractions import Fraction
from typing import Any, Iterator

FIELDS = ("legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total")

STATEMENT_PHRASES: dict[str, tuple[str, ...]] = {
    "legal_name": ("legal name", "registered name", "registered as", "registered company",
                   "legal entity", "name of record"),
    "hq_city": ("headquartered in", "headquarters in", "head office in", "based in",
                "registered office in", "registered seat in"),
    "ceo": ("chief executive officer", "chief executive", "CEO"),
    "founded_year": ("founded", "founding", "established", "incorporated"),
    "headcount_range": ("employs", "employees", "staff", "people", "headcount", "workforce"),
    "funding_total": ("raised", "funding", "invested", "investment"),
}

NEGATING_PHRASES = ("in talks to", "plans to", "planning to", "wants to", "expects to",
                    "hopes to", "aims to", "seeking", "could", "would", "might", "reportedly",
                    "rumoured", "former", "formerly", "will become", "not")

LEGAL_SUFFIXES = ("Inc.", "Corp.", "LLC", "LLP", "L.P.", "Ltd", "Limited", "Pty Ltd", "plc",
                  "PLC", "GmbH", "AG", "KG", "SE", "AS", "A/S", "ASA", "AB", "Oy", "Oyj",
                  "B.V.", "N.V.", "S.A.", "S.A.S.", "S.L.", "S.r.l.", "S.p.A.", "s.r.o.",
                  "a.s.", "K.K.")
# Suffixes whose final `.` does not end a sentence (A.1).
_DOT_SUFFIXES = tuple(s for s in LEGAL_SUFFIXES if s.endswith("."))

HEADCOUNT_RANGES = ((1, 10, "1-10"), (11, 50, "11-50"), (51, 200, "51-200"),
                    (201, 500, "201-500"), (501, 1000, "501-1000"), (1001, 5000, "1001-5000"),
                    (5001, 10000, "5001-10000"))

_CLOSERS = "\"”’)"


def _is_mark(ch: str) -> bool:
    return unicodedata.category(ch).startswith("M")


def _wc(ch: str) -> bool:
    """A word character: a letter or digit, or a combining mark (which belongs to the
    letter before it, so a decomposed `ü` stays inside its word)."""
    return ch.isalnum() or _is_mark(ch)
_LINE_BREAK = re.compile(r"\r\n|\r|\n")
_WS_RUN = re.compile(r"\s+")


# ---------------------------------------------------------------- pages (§4)

def _is_capitalised(word: str) -> bool:
    """An uppercase letter followed by one or more lowercase letters; combining marks
    after a letter are part of it."""
    if not word or not word[0].isupper():
        return False
    rest = [c for c in word[1:] if not _is_mark(c)]
    return len(rest) >= 1 and all(c.islower() for c in rest)


def _is_header_line(line: str) -> bool:
    name, sep, rest = line.partition(":")
    if not sep or not name:
        return False
    if rest and not rest.startswith(" "):
        return False
    return all(_is_capitalised(part) for part in name.split("-"))


def split_page(text: str) -> tuple[list[str], str]:
    """(header lines, prose). A text whose first line is not a header line is all prose;
    otherwise the header runs to the first empty line (no characters at all) and the prose
    follows it."""
    lines: list[tuple[str, int]] = []   # (line, index where the next line starts)
    pos = 0
    for m in _LINE_BREAK.finditer(text):
        lines.append((text[pos:m.start()], m.end()))
        pos = m.end()
    lines.append((text[pos:], len(text)))
    if not _is_header_line(lines[0][0]):
        return [], text
    header = []
    for line, next_start in lines:
        if line == "":
            return header, text[next_start:]
        header.append(line)
    return header, ""


# ---------------------------------------------------------------- A.1 sentences

def collapse_ws(text: str) -> str:
    """Every run of whitespace written as a single space."""
    return _WS_RUN.sub(" ", text)


def split_lines(prose: str) -> list[str]:
    return _LINE_BREAK.split(prose)


def _ends_with_dot_suffix(line: str, dot_index: int) -> bool:
    """True when the `.` at dot_index ends a legal-form suffix written as a whole word."""
    for suffix in _DOT_SUFFIXES:
        start = dot_index - len(suffix) + 1
        if start < 0 or line[start:dot_index + 1] != suffix:
            continue
        if start == 0 or not _wc(line[start - 1]):
            return True
    return False


def _sentence_spans(line: str) -> Iterator[tuple[int, int]]:
    """(start, end) of each sentence of one line, before stripping."""
    start = 0
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch in ".!?":
            j = i + 1
            while j < n and line[j] in _CLOSERS:
                j += 1
            if j < n and line[j].isspace():
                if not (ch == "." and _ends_with_dot_suffix(line, i)):
                    yield start, j
                    start = j
                    i = j
                    continue
        i += 1
    yield start, n


def split_sentences(line: str) -> list[str]:
    """The sentences of one line, each without surrounding whitespace; empties dropped."""
    out = []
    for a, b in _sentence_spans(line):
        s = line[a:b].strip()
        if s:
            out.append(s)
    return out


def prose_sentences(prose: str) -> list[str]:
    out: list[str] = []
    for line in split_lines(prose):
        out.extend(split_sentences(line))
    return out


def is_single_sentence(excerpt: str) -> bool:
    return len(split_sentences(collapse_ws(excerpt))) == 1


# ---------------------------------------------------------------- matching helpers

def _whole_word_matches(text: str, phrase: str) -> list[tuple[int, int]]:
    """Case-insensitive, whole-word occurrences of `phrase` in `text`."""
    spans = []
    for m in re.finditer(re.escape(phrase), text, re.IGNORECASE):
        a, b = m.start(), m.end()
        if a > 0 and _wc(text[a - 1]):
            continue
        if b < len(text) and _wc(text[b]):
            continue
        spans.append((a, b))
    return spans


def _contains(text: str, phrase: str) -> bool:
    return bool(_whole_word_matches(text, phrase))


def company_name(domain: str) -> str:
    return domain.split(".", 1)[0].replace("-", " ")


def names_company(sentence: str, domain: str) -> bool:
    return _contains(sentence, domain) or _contains(sentence, company_name(domain))


def has_statement(sentence: str, field: str) -> bool:
    return any(_contains(sentence, p) for p in STATEMENT_PHRASES[field])


def has_negation(sentence: str) -> bool:
    return any(_contains(sentence, p) for p in NEGATING_PHRASES)


def _alnum_runs(text: str) -> Iterator[tuple[int, int]]:
    """Maximal runs of letters and digits."""
    i, n = 0, len(text)
    while i < n:
        if _wc(text[i]):
            j = i
            while j < n and _wc(text[j]):
                j += 1
            yield i, j
            i = j
        else:
            i += 1


def _word_at(text: str, i: int) -> tuple[int, int] | None:
    """The maximal alnum run starting exactly at i (none if a letter/digit precedes i)."""
    if i >= len(text) or not _wc(text[i]):
        return None
    if i > 0 and _wc(text[i - 1]):
        return None
    j = i
    while j < len(text) and _wc(text[j]):
        j += 1
    return i, j


def _capitalised_at(text: str, i: int) -> int | None:
    """End of a capitalised word starting at i, or None."""
    span = _word_at(text, i)
    if span and _is_capitalised(text[span[0]:span[1]]):
        return span[1]
    return None


def _is_uppercase_word(word: str) -> bool:
    if not word or not word[0].isupper():
        return False
    letters = [c for c in word if not _is_mark(c)]
    return len(letters) >= 2 and all(c.isupper() for c in letters)


def _cap_or_upper_at(text: str, i: int) -> int | None:
    span = _word_at(text, i)
    if span:
        word = text[span[0]:span[1]]
        if _is_capitalised(word) or _is_uppercase_word(word):
            return span[1]
    return None


# ---------------------------------------------------------------- A.4 numbers and amounts

_NUM = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
# A number may not continue into further digits, or into `,`/`.` followed by a digit.
_NUM_END = r"(?![\d]|[.,]\d)"
_SCALES = {"k": 1000, "thousand": 1000, "m": 10**6, "mn": 10**6, "million": 10**6,
           "bn": 10**9, "billion": 10**9}
_CURRENCY_PREFIX = re.compile(r"US\$|\$|USD", re.IGNORECASE | re.ASCII)
_NUM_AT = re.compile(rf"{_NUM}{_NUM_END}", re.ASCII)
_SHORT_SCALES = ("mn", "bn", "k", "m")
_WORD_SCALES = ("thousand", "million", "billion")
_AMOUNT_DOLLARS = re.compile(
    rf"(?P<num>{_NUM}){_NUM_END}(?: (?P<word>thousand|million|billion))? (?:US )?dollars",
    re.IGNORECASE | re.ASCII)
_NUMBER_TOKEN = re.compile(r"\d+(?:[.,]\d+)*", re.ASCII)
_NUMBER_VALID = re.compile(rf"{_NUM}", re.ASCII)


@dataclass(frozen=True)
class Amount:
    start: int
    end: int
    dollars: int | None   # None when it does not come to whole dollars


def _number_start_ok(text: str, a: int) -> bool:
    """No letter/digit directly before, and not joined to digits before by `,`/`.`."""
    if a > 0 and _wc(text[a - 1]):
        return False
    if a > 1 and text[a - 1] in ",." and text[a - 2].isdigit():
        return False
    return True


def _make_amount(a: int, b: int, number: str, scale: int) -> Amount | None:
    try:
        value = Fraction(number.replace(",", "")) * scale   # exact, any length
    except (ValueError, ZeroDivisionError):
        return None
    dollars = value.numerator if value.denominator == 1 else None
    return Amount(a, b, dollars)


def _end_ok(text: str, b: int) -> bool:
    return b >= len(text) or not _wc(text[b])


def _starts_with_ci(text: str, word: str, at: int) -> bool:
    """ASCII case-insensitive `startswith`, on the original text (offsets stay exact)."""
    piece = text[at:at + len(word)]
    return len(piece) == len(word) and piece.isascii() and piece.lower() == word


def _currency_amounts(text: str) -> Iterator[Amount]:
    """`$`, `US$` or `USD`, an optional space, a number, an optional scale."""
    for p in _CURRENCY_PREFIX.finditer(text):
        a = p.start()
        if a > 0 and _wc(text[a - 1]):
            continue
        at = p.end()
        if text.startswith(" ", at):
            at += 1
        n = _NUM_AT.match(text, at)
        if n is None:
            continue
        # Candidate endings, longest first: a scale glued to the number, a scale word
        # after one space, or no scale. The longest one that ends the amount counts.
        candidates: list[tuple[int, int]] = []
        for short in _SHORT_SCALES:
            if _starts_with_ci(text, short, n.end()):
                candidates.append((n.end() + len(short), _SCALES[short]))
        for word in _WORD_SCALES:
            if _starts_with_ci(text, " " + word, n.end()):
                candidates.append((n.end() + 1 + len(word), _SCALES[word]))
        candidates.append((n.end(), 1))
        for end, scale in sorted(candidates, key=lambda c: -c[0]):
            if _end_ok(text, end):
                amount = _make_amount(a, end, n.group(0), scale)
                if amount is not None:
                    yield amount
                break


def _dollar_amounts(text: str) -> Iterator[Amount]:
    """A number, an optional scale word, then `dollars` or `US dollars`."""
    pos = 0
    while True:
        m = _AMOUNT_DOLLARS.search(text, pos)
        if m is None:
            return
        pos = m.start() + 1
        if not _number_start_ok(text, m.start()) or not _end_ok(text, m.end()):
            continue
        scale = _SCALES[(m.group("word") or "").lower()] if m.group("word") else 1
        amount = _make_amount(m.start(), m.end(), m.group("num"), scale)
        if amount is not None:
            yield amount


def _amounts(text: str) -> list[Amount]:
    found = {(x.start, x.end): x for x in _currency_amounts(text)}
    for x in _dollar_amounts(text):
        found.setdefault((x.start, x.end), x)
    return sorted(found.values(), key=lambda x: (x.start, x.end))


@dataclass(frozen=True)
class Number:
    start: int
    end: int
    text: str


def _numbers(text: str) -> list[Number]:
    """Numbers as A.4 defines them (digits not next to a letter, well-formed grouping)."""
    out = []
    for m in _NUMBER_TOKEN.finditer(text):
        a, b = m.start(), m.end()
        if a > 0 and _wc(text[a - 1]):
            continue
        if b < len(text) and _wc(text[b]):
            continue
        token = m.group(0)
        if not _NUMBER_VALID.fullmatch(token):
            continue
        out.append(Number(a, b, token))
    return out


def _outside(spans: list[Amount], n: Number) -> bool:
    return not any(s.start < n.end and n.start < s.end for s in spans)


# ---------------------------------------------------------------- A.4 per-field formats

def _founded_years(text: str) -> list[int]:
    amounts = _amounts(text)
    out = []
    for n in _numbers(text):
        if len(n.text) == 4 and n.text.isdigit() and _outside(amounts, n):
            year = int(n.text)
            if 1800 <= year <= 2099:
                out.append(year)
    return out


def headcount_range(count: int) -> str:
    for low, high, label in HEADCOUNT_RANGES:
        if low <= count <= high:
            return label
    return "10001+"


def _headcounts(text: str) -> list[str]:
    amounts = _amounts(text)
    out = []
    for n in _numbers(text):
        if "." in n.text or not _outside(amounts, n):
            continue
        count = int(n.text.replace(",", ""))
        if count >= 1:
            out.append(headcount_range(count))
    return out


def _funding(text: str) -> list[int]:
    return [a.dollars for a in _amounts(text) if a.dollars is not None]


def _legal_names(text: str, domain: str) -> list[str]:
    out = []
    starts = _whole_word_matches(text, domain) + _whole_word_matches(text, company_name(domain))
    for a, b in sorted(set(starts)):
        pos = b
        value = None
        while True:
            end = _suffix_after(text, pos)
            if end is not None:
                value = text[a:end]
                break
            if pos < len(text) and text[pos] == " ":
                word_end = _cap_or_upper_at(text, pos + 1)
                if word_end is not None:
                    pos = word_end
                    continue
            break
        if value is not None:
            out.append(value)
    return out


def _suffix_after(text: str, pos: int) -> int | None:
    """End of `[,] <suffix>` starting at pos (shortest suffix), or None."""
    if text.startswith(", ", pos):
        at = pos + 2
    elif text.startswith(" ", pos):
        at = pos + 1
    else:
        return None
    best = None
    for suffix in LEGAL_SUFFIXES:
        if not text.startswith(suffix, at):
            continue
        end = at + len(suffix)
        if end < len(text) and _wc(text[end]):
            continue
        if best is None or end < best:
            best = end
    return best


def _hq_cities(text: str) -> list[str]:
    out = []
    for phrase in STATEMENT_PHRASES["hq_city"]:
        for _, b in _whole_word_matches(text, phrase):
            if not text.startswith(" ", b):
                continue
            start = b + 1
            end = _capitalised_at(text, start)
            if end is None:
                continue
            # Not part of a longer run: no capitalised word joined on the left.
            if start >= 2 and text[start - 1] in " -" and _left_capitalised(text, start - 1):
                continue
            while end < len(text) and text[end] in " -":
                nxt = _capitalised_at(text, end + 1)
                if nxt is None:
                    break
                end = nxt
            out.append(text[start:end])
    return out


def _left_capitalised(text: str, sep: int) -> bool:
    """Whether a capitalised word ends directly before position `sep`."""
    j = sep
    i = j
    while i > 0 and _wc(text[i - 1]):
        i -= 1
    return i < j and _is_capitalised(text[i:j])


def _person_names(text: str, domain: str) -> list[str]:
    # Take out the company's name and the CEO phrases: they separate the words around them.
    masked = list(text)
    for phrase in (company_name(domain),) + STATEMENT_PHRASES["ceo"]:
        for a, b in _whole_word_matches(text, phrase):
            for k in range(a, b):
                masked[k] = "\x00"
    m = "".join(masked)
    out = []
    i, n = 0, len(m)
    while i < n:
        end = _capitalised_at(m, i)
        if end is None:
            i += 1
            continue
        words = 1
        run_end = end
        while run_end < n and m[run_end] == " ":
            nxt = _capitalised_at(m, run_end + 1)
            if nxt is None:
                break
            run_end = nxt
            words += 1
        if 2 <= words <= 3:
            out.append(text[i:run_end])
        i = run_end
    return out


# ---------------------------------------------------------------- A.2 the rule

def _values(field: str, sentence: str, domain: str) -> list[Any]:
    if field == "legal_name":
        return _legal_names(sentence, domain)
    if field == "hq_city":
        return _hq_cities(sentence)
    if field == "ceo":
        return _person_names(sentence, domain)
    if field == "founded_year":
        return _founded_years(sentence)
    if field == "headcount_range":
        return _headcounts(sentence)
    if field == "funding_total":
        return _funding(sentence)
    raise ValueError(field)


def field_value(field: str, sentence: str, domain: str) -> Any | None:
    """The value V that `sentence` supports for `field` under A.2 rules 2-5, or None.

    `sentence` is taken as written; callers collapse whitespace first when they cite the
    collapsed form.
    """
    if not names_company(sentence, domain):
        return None
    if not has_statement(sentence, field):
        return None
    if has_negation(sentence):
        return None
    values = _values(field, sentence, domain)
    if not values:
        return None
    first = values[0]
    if any(v != first for v in values[1:]):
        return None
    return first


def supports(field: str, excerpt: str, value: Any, domain: str) -> bool:
    """Whether `excerpt`, read on its own, supports `value` for `field` (A.2 rules 1-5)."""
    text = collapse_ws(excerpt).strip()
    if not text or not is_single_sentence(text):
        return False
    found = field_value(field, text, domain)
    if found is None:
        return False
    return found == value and type(found) is type(value)


# ---------------------------------------------------------------- claims from a page

@dataclass(frozen=True)
class Claim:
    field: str
    value: Any
    excerpt: str


def find_claims(text: str, domain: str, *, has_header: bool = True) -> list[Claim]:
    """Every (field, value, excerpt) the prose of `text` supports for this company.

    Excerpts are prose sentences with whitespace runs written as one space, 1 to 500
    characters long. With has_header=False the text is taken as all prose (a snippet).
    """
    prose = split_page(text)[1] if has_header else text
    claims = []
    for raw in prose_sentences(prose):
        sentence = collapse_ws(raw)
        if not (1 <= len(sentence) <= 500) or not is_single_sentence(sentence):
            continue
        for field in FIELDS:
            value = field_value(field, sentence, domain)
            if value is not None:
                claims.append(Claim(field, value, sentence))
    return claims
