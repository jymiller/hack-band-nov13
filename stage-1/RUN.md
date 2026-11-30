# Running stage 1

The only requirement is Docker. The build downloads the base image and the Python
dependencies, so it needs network access. No other setup is needed.

## Build and start

From this folder (`stage-1/`):

```sh
docker build -t dossier-stage-1 . && docker run --rm --name dossier-stage-1 \
  -e PORT=8080 -p 8080:8080 \
  -e NIMBLE_API_KEY -e NIMBLE_BASE_URL \
  -e TAVILY_API_KEY -e TAVILY_BASE_URL \
  dossier-stage-1
```

The service runs in the foreground. Stop it with Ctrl-C, or with
`docker stop dossier-stage-1` from another terminal.

## Check it

```sh
curl http://localhost:8080/health
```

It answers `{"status":"ok"}`.

## Port

The service listens on `0.0.0.0` on the port in `PORT` (default `8080`). To use another
port, change both values, for example `-e PORT=8000 -p 8000:8000`.

## Provider settings

Each `-e NAME` above passes the variable from your shell into the container, and passes
nothing when your shell does not set it.

| Variable | Meaning |
|---|---|
| `NIMBLE_API_KEY` | Credential for Nimble, the default provider. Needed to research companies |
| `NIMBLE_BASE_URL` | Nimble endpoint. Leave unset for the live provider; never set it to an empty value |
| `TAVILY_API_KEY` | Credential for Tavily (optional) |
| `TAVILY_BASE_URL` | Tavily endpoint (optional). Tavily is used only when this and `TAVILY_API_KEY` are both set |

The service starts and answers `/health` without any of them.

Without a reachable provider a build ends `failed`.

## Run against the mock web (offline)

The kickoff package's mock web stands in for the providers, with fictional companies on
`.test` domains. Set `KICKOFF` to your copy of that package, then run from this folder:

```sh
KICKOFF=/path/to/sf-buildathon-2026
docker build -t dossier-web "$KICKOFF/challenges/dossier/web"
docker network create dossier
docker run --rm -d --name web --network dossier \
  -v "$KICKOFF/challenges/dossier/web/corpus/sample:/data/corpus:ro" dossier-web
docker build -t dossier-stage-1 .
docker run --rm -d --name dossier-stage-1 --network dossier \
  -e PORT=8000 -p 8000:8000 \
  -e NIMBLE_API_KEY=local -e NIMBLE_BASE_URL=http://web:8080/nimble \
  -e TAVILY_API_KEY=local -e TAVILY_BASE_URL=http://web:8080/tavily \
  dossier-stage-1
```

Sign up, start a build and read the dossier (the build takes a few seconds; repeat the
last command until `state` is no longer `building`):

```sh
curl -s -X POST http://localhost:8000/auth/signup -H 'Content-Type: application/json' \
  -d '{"email":"ada@example.com","password":"correct horse","display_name":"Ada"}'
TOKEN=...   # the "token" value from the reply
curl -s -X POST http://localhost:8000/dossiers -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $TOKEN" -H 'Idempotency-Key: first-build' \
  -d '{"domain":"corvid-security.test"}'
curl -s http://localhost:8000/dossiers/corvid-security.test -H "Authorization: Bearer $TOKEN"
```

Clean up:

```sh
docker stop dossier-stage-1 web && docker network rm dossier
```

## State

State is held in memory and does not survive a restart.
