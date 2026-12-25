import sys

from ..conpty import attach
from . import run

if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: python -m maclayer.macrun.tools NAME [ARGUMENTS]")
    attach()
    raise SystemExit(run(sys.argv[1], sys.argv[2:]))
