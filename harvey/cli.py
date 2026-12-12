"""The old ``harvey`` command: says it moved, then runs ``inroad``."""

import sys
from pathlib import Path

from harvey import NOTICE


def _find_inroad():
    """An editable install made before the rename only maps the ``harvey``
    package, so after a plain ``git pull`` Python can't see ``inroad``
    until ``pip install -e .`` runs again. It sits next to this package in
    the same checkout, so point Python at the checkout."""
    try:
        import inroad  # noqa: F401
    except ModuleNotFoundError:
        checkout = Path(__file__).resolve().parent.parent
        if (checkout / "inroad" / "__init__.py").is_file():
            sys.path.insert(0, str(checkout))


def main():
    print(NOTICE, file=sys.stderr)
    _find_inroad()
    from inroad.cli import main as inroad_main
    sys.argv[0] = "inroad"
    return inroad_main()
