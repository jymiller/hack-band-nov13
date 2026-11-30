"""S4: Appendix A support engine, table-driven from the spec's rules."""
import pytest

from dossier_service import support as S

D = "acme-robotics.test"


@pytest.mark.parametrize("field,excerpt,value", [
    # The spec's example table.
    ("ceo", "Dana Ruiz has led Acme Robotics as chief executive since 2021.", "Dana Ruiz"),
    ("ceo", "Acme Robotics CEO: Sam Ortiz.", "Sam Ortiz"),
    ("founded_year", "Acme Robotics was founded in 2014.", 2014),
    ("headcount_range", "Acme Robotics employs about 120 people.", "51-200"),
    ("funding_total", "Acme Robotics is reportedly in talks to raise $40M.", None),
    ("hq_city", "Acme Robotics opened a sales office in Porto.", None),
    # §4 examples.
    ("funding_total", "Acme Robotics has raised $12M.", 12000000),
    ("funding_total", "Acme Robotics has raised 12 million dollars.", 12000000),
    # Amount forms.
    ("funding_total", "Acme Robotics raised $12.5 million.", 12500000),
    ("funding_total", "Acme Robotics raised US$12 million.", 12000000),
    ("funding_total", "Acme Robotics raised USD 12 million.", 12000000),
    ("funding_total", "Acme Robotics raised $12m.", 12000000),
    ("funding_total", "Acme Robotics raised $12mn.", 12000000),
    ("funding_total", "Acme Robotics raised $1.2bn.", 1200000000),
    ("funding_total", "Acme Robotics raised $500k.", 500000),
    ("funding_total", "Acme Robotics raised $12,000,000.", 12000000),
    ("funding_total", "Acme Robotics raised 12,000,000 US dollars.", 12000000),
    ("funding_total", "Acme Robotics raised 3 thousand dollars.", 3000),
    ("funding_total", "Acme Robotics raised $12 Million.", 12000000),
    ("funding_total", "Acme Robotics raised €12 million.", None),            # other currency
    ("funding_total", "Acme Robotics raised A$12 million.", None),           # letter before $
    ("funding_total", "Acme Robotics raised $12.50.", None),                 # not whole dollars
    ("funding_total", "Acme Robotics raised $1.2345k.", None),               # not whole dollars
    ("funding_total", "Acme Robotics raised $12M and $15M.", None),          # two values
    ("funding_total", "Acme Robotics raised $12M, or 12 million dollars.", 12000000),
    ("funding_total", "Acme Robotics raised $12Mx.", None),
    # Years.
    ("founded_year", "Acme Robotics was founded in 2014, raising $2000 in 2014.", 2014),
    ("founded_year", "Acme Robotics was founded in 1799.", None),
    ("founded_year", "Acme Robotics was founded in 2100.", None),
    ("founded_year", "Acme Robotics was founded in 2,014.", None),
    ("founded_year", "Acme Robotics was founded in FY2014.", None),
    ("founded_year", "Acme Robotics was founded in 2014 or 2015.", None),
    ("founded_year", "Acme Robotics raised $2014 when it was founded.", None),  # part of an amount
    ("founded_year", "Acme Robotics was incorporated in 1999.", 1999),
    # Headcount.
    ("headcount_range", "Acme Robotics has 51-200 employees.", "51-200"),
    ("headcount_range", "Acme Robotics has 40-60 employees.", None),
    ("headcount_range", "Acme Robotics has 1,200 staff.", "1001-5000"),
    ("headcount_range", "Acme Robotics has 10,001 staff.", "10001+"),
    ("headcount_range", "Acme Robotics has 10 staff.", "1-10"),
    ("headcount_range", "Acme Robotics has 0 staff.", None),
    ("headcount_range", "Acme Robotics has 12.5 staff.", None),
    ("headcount_range", "Acme Robotics, founded in 2014, employs 120 people.", None),
    ("headcount_range", "Acme Robotics raised $5M and employs 120 people.", "51-200"),
    # Legal name.
    ("legal_name", "The legal name of Acme Robotics is Acme Robotics, Inc. today.",
     "Acme Robotics, Inc."),
    ("legal_name", "Acme Robotics Holdings Inc. is the legal entity.", "Acme Robotics Holdings Inc."),
    ("legal_name", "Acme Robotics AS Holdings AG is the legal entity.", "Acme Robotics AS"),
    ("legal_name", "Acme Robotics S.A.S. is the legal entity.", "Acme Robotics S.A.S."),
    ("legal_name", "Acme Robotics Pty Ltd is the registered company.", "Acme Robotics Pty Ltd"),
    ("legal_name", "Acme Robotics Inc is the legal entity.", None),
    ("legal_name", "Acme Robotics, Inc.x is the legal entity.", None),
    ("legal_name", "Registered as Acme Robotics GmbH or Acme Robotics AG.", None),
    ("legal_name", "Registered as ACME ROBOTICS, INC. here.", None),         # suffix exact case
    ("legal_name", "Registered as ACME ROBOTICS LLC here.", "ACME ROBOTICS LLC"),
    # HQ city.
    ("hq_city", "Acme Robotics is headquartered in San Francisco, California.", "San Francisco"),
    ("hq_city", "Acme Robotics is based in Saint-Étienne.", "Saint-Étienne"),
    ("hq_city", "Acme Robotics is based in Zürich.", "Zürich"),
    ("hq_city", "Acme Robotics is based in the city of Lisbon.", None),
    ("hq_city", "Acme Robotics is headquartered in Lisbon and has a head office in Porto.", None),
    ("hq_city", "Based in Lisbon, Acme Robotics ships worldwide.", "Lisbon"),
    ("hq_city", "Acme Robotics is Based In Lisbon.", None),   # part of a longer run
    ("hq_city", "Acme Robotics is based in  Lisbon.", None),  # not one space
    # CEO.
    ("ceo", "Chief Executive Officer Dana Ruiz runs Acme Robotics.", "Dana Ruiz"),
    ("ceo", "Acme Robotics chief executive Dana Maria Ruiz spoke.", "Dana Maria Ruiz"),
    ("ceo", "Acme Robotics CEO Dana Maria Lopez Ruiz spoke.", None),        # four words
    ("ceo", "Acme Robotics CEO Dana Ruiz met Sam Ortiz.", None),             # two names
    ("ceo", "Acme Robotics CEO Jörg Müller spoke.", "Jörg Müller"),
    ("ceo", "Acme Robotics is led by CEO Dana.", None),
    ("ceo", "The former CEO of Acme Robotics is Dana Ruiz.", None),
    ("ceo", "Acme Robotics' CEO is Dana Ruiz.", "Dana Ruiz"),
])
def test_field_value(field, excerpt, value):
    assert S.field_value(field, excerpt, D) == value
    if value is not None:
        assert S.supports(field, excerpt, value, D)


@pytest.mark.parametrize("excerpt", [
    "Acme Robotics has not raised $12M.",
    "Acme Robotics could raise $12M.",
    "Acme Robotics plans to raise $12M.",
    "Acme Robotics is seeking $12M of funding.",
    "Acme Robotics will become public after it raised $12M.",
    "Acme Robotics, formerly Acme Bots, raised $12M.",
    "Acme Robotics raised $12M, rumoured sources said.",
])
def test_negations(excerpt):
    assert S.field_value("funding_total", excerpt, D) is None


def test_whole_word_and_case():
    assert S.field_value("funding_total", "ACME ROBOTICS RAISED $12M.", D) == 12000000
    assert S.field_value("funding_total", "acme-robotics.test raised $12M.", D) == 12000000
    # Not whole words: no company name, or no phrase.
    assert S.field_value("funding_total", "Acme Roboticsx raised $12M.", D) is None
    assert S.field_value("funding_total", "Acme Robotics fundraised $12M.", D) is None
    # 'not' inside a word is not a negation.
    assert S.field_value("funding_total", "Acme Robotics raised $12M in Nottingham.", D) == 12000000
    assert S.field_value("funding_total", "Acme Robotics raised $12M.", "other.test") is None
    # A phrase with a space matches one space only.
    assert S.field_value("ceo", "Acme Robotics chief  executive Dana Ruiz.", D) is None


def test_sentences():
    assert S.split_sentences("Acme Robotics, Inc. was founded. It said \"hi.\" Then (ok.) end! "
                             "And? More") == [
        "Acme Robotics, Inc. was founded.", "It said \"hi.\"", "Then (ok.)", "end!", "And?",
        "More"]
    assert S.split_sentences("Acme S.A. builds. B.V. too.") == ["Acme S.A. builds.", "B.V. too."]
    assert S.split_sentences("MegaCorp. Next.") == ["MegaCorp.", "Next."]
    assert S.split_sentences("Visit acme.test today. Ok") == ["Visit acme.test today.", "Ok"]
    assert S.split_sentences("He said “yes.” Then") == ["He said “yes.”", "Then"]
    assert S.split_sentences("Wait?! Yes") == ["Wait?!", "Yes"]
    assert S.split_sentences("   ") == []
    assert S.is_single_sentence("Acme Robotics, Inc. was founded in 2014.")
    assert not S.is_single_sentence("Acme was founded. In 2014.")
    assert S.is_single_sentence("Acme was founded.\n")
    assert not S.supports("founded_year", "Acme Robotics was founded. In 2014.", 2014, D)


def test_split_page():
    text = "Kind: news\nFirst-Published-By: wire.test\nFacts: {\"ceo\": \"X Y\"}\n\nBody one.\n\nBody two."
    header, prose = S.split_page(text)
    assert header == ["Kind: news", "First-Published-By: wire.test", 'Facts: {"ceo": "X Y"}']
    assert prose == "Body one.\n\nBody two."
    assert S.split_page("Acme Robotics CEO: Sam Ortiz.\n\nMore.") == (
        [], "Acme Robotics CEO: Sam Ortiz.\n\nMore.")
    assert S.split_page("Plain prose.") == ([], "Plain prose.")


def test_find_claims_ignores_header():
    text = ("Kind: own\nFacts: {\"ceo\": \"Acme Robotics CEO: Sam Ortiz.\"}\n"
            "Note: Acme Robotics was founded in 2001.\n\n"
            "Acme Robotics was founded in 2014.  Dana Ruiz has led Acme Robotics as\tchief "
            "executive since 2021.\nAcme Robotics has raised $12M.")
    claims = S.find_claims(text, D)
    assert {(c.field, c.value) for c in claims} == {
        ("founded_year", 2014), ("ceo", "Dana Ruiz"), ("funding_total", 12000000)}
    ceo = next(c for c in claims if c.field == "ceo")
    assert ceo.excerpt == "Dana Ruiz has led Acme Robotics as chief executive since 2021."
    for c in claims:
        assert S.supports(c.field, c.excerpt, c.value, D)
        assert 1 <= len(c.excerpt) <= 500


def test_find_claims_skips_long_sentences():
    long = "Acme Robotics was founded in 2014 " + "and so on " * 60 + "."
    assert S.find_claims(long, D, has_header=False) == []


def test_supports_type_strict():
    assert not S.supports("founded_year", "Acme Robotics was founded in 2014.", "2014", D)


# ---- fix round 1 (reviewer S4 REJECT, tester report 4, planner rulings) ----

def test_scales_not_shifted_by_case_mapping():
    d = "acme.test"
    assert S.field_value("funding_total", "İlker says Acme raised $12 million.", d) == 12000000
    assert S.field_value("funding_total", "İ Acme raised $3 billion in funding.", d) == 3000000000
    assert S.field_value("funding_total", "İİ Acme raised $12M.", d) == 12000000


def test_header_ends_only_at_an_empty_line():
    text = "Title: x\n \nSource: Acme was founded in 1999.\n\nbody"
    assert S.find_claims(text, "acme.test") == []
    assert S.split_page("Kind: x\r\n\r\nAcme was founded in 1999.")[1] == "Acme was founded in 1999."


def test_amounts_are_exact():
    d = "acme-robotics.test"
    assert S.field_value("funding_total", "Acme Robotics raised $1.00000000000000000000000000001.",
                         d) is None
    big = "99999999999999999999999999999999"
    assert S.field_value("funding_total", f"Acme Robotics raised ${big}.", d) == int(big)
    assert S.field_value("funding_total", "Acme Robotics raised $1.5bn.", d) == 1500000000


def test_combining_marks_belong_to_the_word():
    zurich = "Zürich"
    assert S.field_value("hq_city", f"Acme Robotics is based in {zurich}.", D) == zurich
    assert S.field_value("ceo", "Acme Robotics CEO Jörg Müller spoke.", D) == \
        "Jörg Müller"
    # A mark after a name match means the match is not a whole word.
    assert S.field_value("funding_total", "Acme Roboticś raised $12M.", D) is None
