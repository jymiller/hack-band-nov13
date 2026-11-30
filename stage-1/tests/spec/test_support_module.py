"""Appendix A against the service's pure support module, by its published interface:
supports(field, excerpt, value, domain), field_value(field, sentence, domain),
find_claims(text, domain, has_header=True) -> [Claim(field, value, excerpt)].
"""
import json
import random
import sys
from pathlib import Path

import pytest

import appendix
import cases
from fakeweb import SAMPLE

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
support = pytest.importorskip("dossier_service.support")

FIELDS = list(appendix.PHRASES)


def claims(text, domain):
    page = "Kind: own\nRegistrant: x.test\n\n" + text
    out = support.find_claims(page, domain)
    for c in out:
        assert 1 <= len(c.excerpt) <= 500
        assert c.excerpt in appendix.collapse(text), c
        assert appendix.supports(c.excerpt, c.field, c.value, domain), c
    return out


@pytest.mark.parametrize("i", range(len(cases.CASES)), ids=[c[0] for c in cases.CASES])
def test_case(i):
    cid, field, want, text = cases.CASES[i]
    d = cases.domain_for(i, cid)
    name = cases.company_name(d)
    text = text.replace("{N}", name).replace("{D}", d)
    if isinstance(want, str):
        want = want.replace("{N}", name).replace("{D}", d)
    got = {c.value for c in claims(text, d) if c.field == field}
    assert got == (set() if want is None else {want}), text[:200]


@pytest.mark.parametrize("field,value,excerpt", [
    ("ceo", "Dana Ruiz", "Dana Ruiz has led Acme Robotics as chief executive since 2021."),
    ("ceo", "Sam Ortiz", "Acme Robotics CEO: Sam Ortiz."),
    ("founded_year", 2014, "Acme Robotics was founded in 2014."),
    ("headcount_range", "51-200", "Acme Robotics employs about 120 people."),
    ("funding_total", 12000000, "Acme Robotics has raised $12M."),
    ("funding_total", 12000000, "Acme Robotics has raised 12 million dollars.")])
def test_spec_examples(field, value, excerpt):
    assert support.supports(field, excerpt, value, "acme-robotics.test")


@pytest.mark.parametrize("excerpt", [
    "Acme Robotics is reportedly in talks to raise $40M.",
    "Acme Robotics opened a sales office in Porto."])
def test_spec_non_examples(excerpt):
    for field, value in (("funding_total", 40000000), ("hq_city", "Porto")):
        assert not support.supports(field, excerpt, value, "acme-robotics.test")


def test_header_and_length():
    d = "acme-robotics.test"
    head = "Summary: Acme Robotics was founded in 2014.\nKind: own\n\nNothing else."
    assert support.find_claims(head, d) == []
    long = "Acme Robotics was founded in 2014 " + "and so on " * 60 + "."
    assert claims(long, d) == []


def test_sample_corpus_differential():
    diffs = []
    for path in sorted(SAMPLE.glob("*.test.json")):
        company = json.loads(path.read_text())
        d = company["domain"]
        for page in company["pages"]:
            want = {(f, v, appendix.collapse(s)) for s in appendix.sentences(page["text"])
                    for f in FIELDS for v in appendix.values(s, f, d)
                    if appendix.supports(s, f, v, d)}
            got = {(c.field, c.value, c.excerpt) for c in claims(page["text"], d)}
            diffs += [(d, "reference only", x) for x in want - got]
            diffs += [(d, "service only", x) for x in got - want]
    assert not diffs, diffs[:20]


TOKENS = (
    ["Acme Robotics", "acme robotics", "ACME ROBOTICS", "acme-robotics.test", "Acme", "Robotics"]
    + appendix.SUFFIXES
    + [p for ps in appendix.PHRASES.values() for p in ps]
    + ["Based In", "Headquarters In", "CEO:", "Chief Executive"]
    + ["not", "former", "could", "notable", "in talks to"]
    + ["Dana", "Ruiz", "Zürich", "New", "York", "AI", "McRae", "Porto", "Holdings", "the", "of",
       "in", "a", "and", "is", "x", "Q3"]
    + ["1", "12", "120", "1,200", "12,000,000", "1,20", "1.2.3", "12.5", "2014", "1799", "2100",
       "0", "10001", "$12", "$12M", "$1.2345", "US$", "USD", "$", "k", "m", "mn", "bn",
       "thousand", "million", "billion", "dollars", "US dollars", "€5", "51-200", "$2014"])
GLUE = [" "] * 12 + ["", ", ", ". ", "-", ": ", "'s ", "  ", "! ", '." ', ".) "]


@pytest.mark.parametrize("seed", range(8))
def test_random_differential(seed):
    rng = random.Random(seed)
    d = "acme-robotics.test"
    diffs = []
    for _ in range(25000):
        field = rng.choice(FIELDS)
        parts = [rng.choice(TOKENS) for _ in range(rng.randint(1, 7))]
        parts.insert(rng.randrange(len(parts) + 1), "Acme Robotics")
        parts.insert(rng.randrange(len(parts) + 1), rng.choice(appendix.PHRASES[field]))
        s = parts[0]
        for p in parts[1:]:
            s += rng.choice(GLUE) + p
        s = appendix.collapse(s)
        if len(appendix.sentences(s)) != 1:
            assert not support.is_single_sentence(s), s
            continue
        assert support.is_single_sentence(s), s
        values = set(appendix.values(s, field, d))
        want = next(iter(values)) if len(values) == 1 and appendix.supports(
            s, field, next(iter(values)), d) else None
        got = support.field_value(field, s, d)
        if got != want:
            diffs.append((field, s, "reference", want, "service", got))
    assert not diffs, (len(diffs), sorted(diffs, key=lambda x: len(x[1]))[:8])
