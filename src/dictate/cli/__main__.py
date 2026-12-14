"""Entry point for ``python -m dictate.cli``."""

import sys

from .main import main

if __name__ == "__main__":
    sys.exit(main())
