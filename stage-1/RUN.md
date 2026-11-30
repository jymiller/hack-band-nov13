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
| `TAVILY_BASE_URL` | Tavily endpoint (optional) |

The service starts and answers `/health` without any of them.

State is held in memory and does not survive a restart.
