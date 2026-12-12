"""``python -m sellbird``: says it moved, then runs Inroad."""

import sys

from sellbird import NOTICE


def main():
    print(NOTICE, file=sys.stderr)
    from inroad.cli import main as inroad_main
    sys.argv[0] = "inroad"
    return inroad_main()


if __name__ == "__main__":
    sys.exit(main())
