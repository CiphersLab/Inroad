"""Compatibility shim: Sellbird is now Inroad.

Kept so an MCP entry or script written before the rename (``python -m
sellbird mcp``) keeps working until it is replaced. New code lives in
``inroad``; nothing here is imported by the app.
"""

import sys

NOTICE = "Sellbird is now Inroad. Run `inroad` instead."

__all__ = ["NOTICE"]
