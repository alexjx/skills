#!/usr/bin/env -S uv run
"""Compatibility entry point for saved standalone watchdog commands."""
from team_server import main


if __name__ == "__main__":
    raise SystemExit(main())
