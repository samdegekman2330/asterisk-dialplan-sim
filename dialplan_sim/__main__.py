"""Allow ``python3 -m dialplan_sim ...``."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
