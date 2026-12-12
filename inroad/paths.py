"""Canonical filesystem locations: the user's home folder for config,
knowledge and state.

Config (inroad.yaml, .env), knowledge (prompts/, skills/) and state (data/)
all live in one home folder. Which folder depends on how the app was
installed, decided once at import:

- ``INROAD_HOME`` set: that folder. Docker pins it to /app, which is not a
  checkout (no pyproject.toml) but is where the volumes are mounted.
- A source checkout (pyproject.toml next to inroad/): the checkout itself,
  so a clone keeps working in place exactly as before.
- Anything else (a pipx or pip install into site-packages): a per-user
  folder, because site-packages is replaced on every upgrade.

``resolve()`` matters: when the package is reached through a symlink (some
editable installs), a bare ``Path(__file__).parent`` would point into
site-packages and the app would silently read/write the wrong files.
"""

import os
import sys
from pathlib import Path
from typing import Mapping

HOME_ENV = "INROAD_HOME"
# Names an install may still be using from before the rename. Read, never
# written: the first command after an upgrade moves the files (see legacy.py).
LEGACY_HOME_ENVS = ("SELLBIRD_HOME", "HARVEY_HOME")
HOME_ENVS = (HOME_ENV, *LEGACY_HOME_ENVS)
APP_DIR = "inroad"
LEGACY_APP_DIRS = ("sellbird", "harvey")

# Where the installed package's parent is: the checkout root for a clone,
# site-packages for an install.
PACKAGE_ROOT = Path(__file__).resolve().parent.parent


def is_checkout(package_root: Path) -> bool:
    """True for a source checkout, never for anything inside site-packages."""
    package_root = Path(package_root)
    return ((package_root / "pyproject.toml").is_file()
            and (package_root / "inroad" / "__init__.py").is_file()
            and "site-packages" not in package_root.parts)


def user_home_default(platform: str, env: Mapping[str, str], home: Path,
                      app_dir: str = APP_DIR) -> Path:
    """The per-user data folder each OS expects an app to use."""
    home = Path(home)
    if platform == "darwin":
        return home / "Library" / "Application Support" / app_dir
    if platform == "win32":
        appdata = env.get("APPDATA")
        return Path(appdata) / app_dir if appdata else home / "AppData" / "Roaming" / app_dir
    return Path(env.get("XDG_DATA_HOME") or home / ".local" / "share") / app_dir


def resolve_home(env: Mapping[str, str] = os.environ, package_root: Path = PACKAGE_ROOT,
                 platform: str = sys.platform, home: Path | None = None) -> Path:
    """First match wins: INROAD_HOME (or the old SELLBIRD_HOME / HARVEY_HOME),
    then a checkout, then the per-user default.

    An install that predates the rename keeps its home folder: if the new
    per-user folder doesn't exist and the old one does, the old one is used in
    place (legacy.py moves the files inside it to the new names). Nothing is
    copied, so a large database is never duplicated and no data is lost.
    """
    for key in HOME_ENVS:
        override = (env.get(key) or "").strip()
        if override:
            return Path(override).expanduser().resolve()
    if is_checkout(package_root):
        return Path(package_root)
    home = Path.home() if home is None else home
    current = user_home_default(platform, env, home)
    if not current.exists():
        for old_dir in LEGACY_APP_DIRS:
            old = user_home_default(platform, env, home, app_dir=old_dir)
            if old.is_dir():
                return old
    return current


PROJECT_ROOT = resolve_home()
