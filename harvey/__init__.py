"""Harvey is now Inroad.

This package only keeps the old ``harvey`` command and ``python -m harvey``
working for a while after the rename, including for clones that ran
``git pull`` without reinstalling. Everything lives in ``inroad``.
"""

NOTICE = ("Harvey is now Inroad. Run `pip install -e .` once, then use `inroad` "
          "instead of `harvey`. The `harvey` command will be removed in a later release.")
