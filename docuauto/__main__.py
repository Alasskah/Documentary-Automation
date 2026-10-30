"""Allows `python -m docuauto ...` from the repository root."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
