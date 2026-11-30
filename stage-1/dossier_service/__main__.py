"""Entrypoint: `python -m dossier_service` listens on 0.0.0.0:$PORT (default 8080)."""
from __future__ import annotations

import os

import uvicorn

from .app import create_app


def main() -> None:
    port = int(os.environ.get("PORT") or "8080")
    uvicorn.run(
        create_app(),
        host="0.0.0.0",
        port=port,
        workers=1,
        backlog=2048,
        log_level="warning",
        access_log=False,
        timeout_keep_alive=30,
        lifespan="on",
    )


if __name__ == "__main__":
    main()
