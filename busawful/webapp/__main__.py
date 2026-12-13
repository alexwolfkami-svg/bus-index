"""Run the Bus Index web app:  python -m busawful.webapp [--host H] [--port P]."""

from __future__ import annotations

import argparse
import os

import uvicorn

from ..logging_setup import setup_logging


def main() -> None:
    setup_logging()
    # Hosts (Render, Railway, Fly, …) inject $PORT and expect 0.0.0.0.
    env_port = int(os.environ.get("PORT", "8800"))
    env_host = os.environ.get("HOST", "0.0.0.0" if "PORT" in os.environ else "127.0.0.1")
    ap = argparse.ArgumentParser(description="Bus Index web app")
    ap.add_argument("--host", default=env_host)
    ap.add_argument("--port", type=int, default=env_port)
    args = ap.parse_args()
    uvicorn.run("busawful.webapp.server:app", host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
