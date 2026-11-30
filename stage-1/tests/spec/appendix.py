"""A reference reading of Appendix A, written from the spec alone, to judge citations."""
import re
from decimal import Decimal

SUFFIXES = ["Inc.", "Corp.", "LLC", "LLP", "L.P.", "Ltd", "Limited", "Pty Ltd", "plc", "PLC",
            "GmbH", "AG", "KG", "SE", "AS", "A/S", "ASA", "AB", "Oy", "Oyj", "B.V.", "N.V.",
            "S.A.", "S.A.S.", "S.L.", "S.r.l.", "S.p.A.", "s.r.o.", "a.s.", "K.K."]
PHRASES = {
    "legal_name": ["legal name", "registered name", "registered as", "registered company",
                   "legal entity", "name of record"],
    "hq_city": ["headquartered in", "headquarters in", "head office in", "based in",
                "registered office in", "registered seat in"],
    "ceo": ["chief executive officer", "chief executive", "CEO"],
    "founded_year": ["founded", "founding", "established", "incorporated"],
    "headcount_range": ["employs", "employees", "staff", "people", "headcount", "workforce"],
    "funding_total": ["raised", "funding", "invested", "investment"]}
NEGATING = ["in talks to", "plans to", "planning to", "wants to", "expects to", "hopes to",
            "aims to", "seeking", "could", "would", "might", "reportedly", "rumoured", "former",
            "formerly", "will become", "not"]
RANGES = [(1, 10), (11, 50), (51, 200), (201, 500), (501, 1000), (1001, 5000), (5001, 10000)]
B, A = r"(?<![^\W_])", r"(?![^\W_])"          # no letter or digit before / after
NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
WHOLE = r"(?<!\d[.,])(?:" + NUM + r")(?![.,]?\d)"      # not a piece of a longer digit run
AMOUNT = re.compile(
    B + r"(?:(?:US\$|\$|USD) ?(?P<n1>" + WHOLE + r")(?:(?P<s1>k|mn|m|bn)| (?P<w1>thousand|million|billion))?"
    r"|(?P<n2>" + WHOLE + r")(?: (?P<w2>thousand|million|billion))? (?:US )?dollars)" + A, re.I)
SCALE = {"k": 10**3, "thousand": 10**3, "m": 10**6, "mn": 10**6, "million": 10**6,
         "bn": 10**9, "billion": 10**9}


def collapse(s):
    return re.sub(r"\s+", " ", s).strip()


def find(word, text):
    return list(re.finditer(B + re.escape(word) + A, text, re.I))


def sentences(prose):
    out = []
    for line in prose.splitlines():
        start = 0
        for m in re.finditer(r"[.!?][\"”’)]*(?=\s)", line):
            if line[m.start()] == "." and any(
                    re.search(B + re.escape(s) + r"$", line[:m.start() + 1]) for s in SUFFIXES):
                continue
            out.append(line[start:m.end()])
            start = m.end()
        out.append(line[start:])
    return [s.strip() for s in out if s.strip()]


def numbers(text):
    """(value, start, end) of every well-formed number."""
    out = []
    for m in re.finditer(r"\d+(?:[.,]\d+)*", text):
        a, b = m.span()
        if (a and text[a - 1].isalpha()) or (b < len(text) and text[b].isalpha()):
            continue
        if re.fullmatch(NUM, m.group()):
            out.append((m.group(), a, b))
    return out


def is_cap(w):
    return len(w) > 1 and w.isalpha() and w[0].isupper() and w[1:].islower()


def values(s, field, domain):
    name = domain.split(".")[0].replace("-", " ")
    if field == "legal_name":
        out = []
        for m in find(name, s) + find(domain, s):
            rest = s[m.end():]
            found = []
            words = re.match(r"(?: [^\W\d_]+)*", rest).group().split(" ")[1:]
            ok = 0
            for w in words:
                if is_cap(w) or (len(w) > 1 and w.isalpha() and w.isupper()):
                    ok += 1
                else:
                    break
            for k in range(ok + 1):
                head = "".join(" " + w for w in words[:k])
                tail = rest[len(head):]
                for suf in SUFFIXES:
                    sm = re.match(r",? " + re.escape(suf) + A, tail)
                    if sm:
                        found.append(s[m.start():m.end() + len(head) + sm.end()])
            if found:
                out.append(min(found, key=len))
        return out
    if field == "hq_city":
        out = []
        for p in PHRASES[field]:
            for m in find(p, s):
                if s[m.end():m.end() + 1] != " ":
                    continue
                i, words = m.end() + 1, None
                last = m.group().split(" ")[-1]
                if is_cap(last):  # "Based In Lisbon": the place would sit inside a longer run
                    continue
                end = i
                while True:
                    w = re.match(r"[^\W\d_]+", s[end:])
                    if not w or not is_cap(w.group()) or re.match(r"[^\W_]", s[end + w.end():] or " "):
                        break
                    words = end = end + w.end()
                    if s[end:end + 1] in (" ", "-"):
                        end += 1
                    else:
                        break
                if words:
                    out.append(s[i:words])
        return out
    if field == "ceo":
        t = s
        for w in [name] + PHRASES["ceo"]:
            t = re.sub(B + re.escape(w) + A, " | ", t, flags=re.I)
        out, run = [], []
        prev_end = None
        for m in re.finditer(r"[^\W_]+", t):
            if is_cap(m.group()) and run and t[prev_end:m.start()] == " ":
                run.append(m)
            else:
                if len(run) in (2, 3):
                    out.append(t[run[0].start():run[-1].end()])
                run = [m] if is_cap(m.group()) else []
            prev_end = m.end()
        if len(run) in (2, 3):
            out.append(t[run[0].start():run[-1].end()])
        return out
    amounts = list(AMOUNT.finditer(s))
    if field == "funding_total":
        out = []
        for m in amounts:
            n = m["n1"] or m["n2"]
            if not re.fullmatch(NUM, n):
                continue
            scale = (m["s1"] or m["w1"] or m["w2"] or "").lower()
            v = Decimal(n.replace(",", "")) * SCALE.get(scale, 1)
            if v == v.to_integral_value():
                out.append(int(v))
        return out
    out = []
    for n, a, b in numbers(s):
        if any(a < m.end() and b > m.start() for m in amounts):
            continue
        if field == "founded_year":
            if re.fullmatch(r"\d{4}", n) and 1800 <= int(n) <= 2099:
                out.append(int(n))
        elif "." not in n:
            v = int(n.replace(",", ""))
            if v >= 1:
                out.append(next((f"{lo}-{hi}" for lo, hi in RANGES if lo <= v <= hi), "10001+"))
    return out


def supports(excerpt, field, value, domain):
    s = collapse(excerpt)
    name = domain.split(".")[0].replace("-", " ")
    if len(sentences(s)) != 1 or not (find(name, s) or find(domain, s)):
        return False
    if not any(find(p, s) for p in PHRASES[field]) or any(find(p, s) for p in NEGATING):
        return False
    vs = values(s, field, domain)
    return bool(vs) and all(v == value for v in vs)
