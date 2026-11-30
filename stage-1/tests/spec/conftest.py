import json
import os
import shlex
import socket
import subprocess
import sys
import time
import uuid
from datetime import datetime

import httpx
import pytest

sys.dont_write_bytecode = True
import cases  # noqa: E402
from fakeweb import FakeWeb  # noqa: E402

T0 = "2026-03-01T09:00:00+00:00"
FIELDS = ["legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total"]
USERS = [{"id": "u_ada", "email": "ada@example.com", "password": "correct horse",
          "display_name": "Ada"},
         {"id": "u_bob", "email": "bob@example.com", "password": "correct horse",
          "display_name": "Bob"}]

# Extra generated companies used by the build checks.
EXTRA = {
    "vexmoor.test": {
        "pages": [("about", "Vexmoor makes pumps.")],
        "hidden": [("filing", "Vexmoor was founded in 2011.\nVexmoor plans to hire. "
                              "Vexmoor is not based in Porto.")],
        "research": [("founded_year", 2011, "filing", "Vexmoor was founded in 2011."),
                     ("hq_city", "Porto", "filing", "Vexmoor is not based in Porto."),
                     ("ceo", "Dana Ruiz", "filing", "Vexmoor plans to hire.")]},
    "twofold.test": {
        "pages": [("a", "Twofold is based in Lisbon.\nTwofold was founded in 2001."),
                  ("b", "Twofold is based in Porto.\nTwofold was founded in 2002.")]},
}


def write_corpus(path):
    def page(domain, slug, text, searchable=True):
        return {"url": f"https://{domain}/{slug}", "kind": "own", "epochs": [0, 1],
                "searchable": searchable, "published_at": None, "true_from": None,
                "title": f"{cases.company_name(domain)} {slug}", "text": text, "facts": {},
                "lineage": {"canonical": None, "first_published_by": None, "registrant": domain}}

    def company(domain, pages, research=()):
        entries = [{"field": f, "value": v, "url": f"https://{domain}/{s}", "excerpt": x}
                   for f, v, s, x in research]
        (path / f"{domain}.json").write_text(json.dumps(
            {"domain": domain, "names": [cases.company_name(domain)], "pages": pages,
             "research": {"nimble": {"0": entries, "1": entries}}}))

    for i, (cid, _, _, text) in enumerate(cases.CASES):
        d = cases.domain_for(i, cid)
        company(d, [page(d, "about",
                         text.replace("{N}", cases.company_name(d)).replace("{D}", d))])
    for d, spec in EXTRA.items():
        company(d, [page(d, s, t) for s, t in spec["pages"]] +
                   [page(d, s, t, False) for s, t in spec.get("hidden", [])],
                spec.get("research", ()))
    # a page whose supporting sentences are only in the header
    d = "headerco.test"
    p = page(d, "about", "Headerco sells things.")
    p["facts"] = {"founded_year": "Headerco was founded in 2014."}
    p["lineage"]["canonical"] = "Headerco is based in Porto."
    company(d, [p], [("founded_year", 2014, "about", "Headerco was founded in 2014."),
                     ("hq_city", "Porto", "about", "Headerco is based in Porto.")])
    # research excerpts cut out of sentences that deny them, on a page no search returns
    d = "cutclaim.test"
    company(d, [page(d, "about", "Cutclaim sells things."),
                page(d, "filing", "It is not true that Cutclaim raised $12M.\n"
                                  "Cutclaim is based in Porto, reportedly.", False)],
            [("funding_total", 12000000, "filing", "Cutclaim raised $12M."),
             ("hq_city", "Porto", "filing", "Cutclaim is based in Porto,")])


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def web(tmp_path_factory):
    gen = tmp_path_factory.mktemp("corpus")
    write_corpus(gen)
    port = int(os.environ.get("SPEC_WEB_PORT", "18099" if os.environ.get("SPEC_BASE_URL") else "0"))
    return FakeWeb(port, gen)


@pytest.fixture(scope="session")
def base_url(web, tmp_path_factory):
    if os.environ.get("SPEC_BASE_URL"):
        yield os.environ["SPEC_BASE_URL"]
        return
    port = free_port()
    image, cmd = os.environ.get("SPEC_IMAGE"), os.environ.get("SPEC_CMD")
    assert image or cmd, "set SPEC_IMAGE, SPEC_CMD or SPEC_BASE_URL"
    host = "host.docker.internal" if image else "127.0.0.1"
    env = {"NIMBLE_API_KEY": "local", "TAVILY_API_KEY": "local",
           "NIMBLE_BASE_URL": f"http://{host}:{web.port}/nimble",
           "TAVILY_BASE_URL": f"http://{host}:{web.port}/tavily"}
    log = tmp_path_factory.mktemp("svc") / "service.log"
    name = f"spec-{uuid.uuid4().hex[:8]}"
    if image:
        args = ["docker", "run", "--rm", "--name", name, "--cpus", "2", "--memory", "3g",
                "-p", f"127.0.0.1:{port}:{port}", "-e", f"PORT={port}",
                "--add-host", "host.docker.internal:host-gateway"]
        for k, v in env.items():
            args += ["-e", f"{k}={v}"]
        proc = subprocess.Popen(args + [image], stdout=log.open("w"), stderr=subprocess.STDOUT)
    else:
        proc = subprocess.Popen(shlex.split(cmd), cwd=os.environ.get("SPEC_CWD", "."),
                                env={**os.environ, **env, "PORT": str(port),
                                     "PYTHONDONTWRITEBYTECODE": "1"},
                                stdout=log.open("w"), stderr=subprocess.STDOUT)
    print(f"\nservice log: {log}")
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 60
        while True:
            try:
                if httpx.get(url + "/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            assert time.time() < deadline and proc.poll() is None, \
                "service not healthy:\n" + log.read_text()[-4000:]
            time.sleep(0.3)
        yield url
    finally:
        if image:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        else:
            proc.terminate()
        try:
            proc.wait(15)
        except subprocess.TimeoutExpired:
            proc.kill()


def ts(value):
    """Parse an RFC 3339 timestamp that must carry an explicit offset."""
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo and "T" in value, value
    return parsed


class Api:
    def __init__(self, url):
        self.url = url
        self.http = httpx.Client(base_url=url, timeout=10,
                                 limits=httpx.Limits(max_connections=60))
        self.tokens = {}

    def req(self, method, path, who="ada", key=None, timeout=5, **kw):
        headers = dict(kw.pop("headers", {}))
        if who:
            headers["Authorization"] = f"Bearer {self.tokens.get(who, who)}"
        if key is not None:
            headers["Idempotency-Key"] = key
        r = self.http.request(method, path, headers=headers, timeout=timeout, **kw)
        assert r.status_code < 500, f"5xx {method} {path}: {r.status_code} {r.text[:500]}"
        if r.status_code >= 400:
            body = r.json()
            assert isinstance(body.get("error"), dict) and body["error"].get("code") \
                and isinstance(body["error"].get("message"), str), f"bad envelope {r.text}"
        if r.content:
            assert r.headers.get("content-type", "").startswith("application/json"), r.headers
        return r

    def reset(self, now=T0, users=USERS):
        r = self.req("POST", "/_test/reset", None, timeout=10, json={"now": now, "users": users})
        assert r.status_code == 204, r.text
        for u in users:
            name = u["email"].split("@")[0]
            self.tokens[name] = self.login(u["email"], u["password"])

    def login(self, email, password="correct horse"):
        r = self.req("POST", "/auth/login", None, json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        return r.json()["token"]

    def clock(self, now):
        r = self.req("POST", "/_test/clock", None, json={"now": now})
        assert r.status_code == 204, r.text

    def create(self, domain, key=None, who="ada"):
        return self.req("POST", "/dossiers", who, key or uuid.uuid4().hex,
                        json={"domain": domain})

    def refresh(self, domain, key=None, who="ada"):
        return self.req("POST", f"/dossiers/{domain}/refresh", who, key or uuid.uuid4().hex)

    def get(self, domain, who="ada"):
        r = self.req("GET", f"/dossiers/{domain}", who)
        assert r.status_code == 200, r.text
        d = r.json()
        assert set(d["fields"]) == set(FIELDS), d["fields"].keys()
        assert d["state"] in ("building", "ready", "failed")
        for f in d["fields"].values():
            if f["value"] is None:
                assert f["status"] == "unknown" and f["citations"] == [], f
            else:
                assert f["status"] == "known" and f["citations"], f
        return d

    def wait(self, domain, seconds=10):
        end = time.time() + seconds
        while True:
            d = self.get(domain)
            if d["state"] != "building":
                return d
            assert time.time() < end, f"{domain} still building after {seconds}s"
            time.sleep(0.1)

    def build(self, domain):
        r = self.create(domain)
        assert r.status_code == 202, r.text
        return self.wait(domain)

    def export(self):
        r = self.req("GET", "/_test/export", None, timeout=10)
        assert r.status_code == 200, r.text
        return r.json()

    def import_(self, body):
        return self.req("POST", "/_test/import", None, timeout=10, json=body)


@pytest.fixture
def api(base_url, web):
    web.reset()
    a = Api(base_url)
    a.reset()
    yield a
    a.http.close()
