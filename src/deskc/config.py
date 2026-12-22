"""The user's own settings: ``~/.config/deskc/config.toml``, and ``config.yaml`` for ``on_event``.

```toml
anthropic_api_key_file = "~/.config/deskc/anthropic.key"
```

The setting is a path to a file. It is never the key. deskc does not read the key file: it checks
the path and its mode, and gives the path to the tool that needs the key. A repository's
``deskc.toml`` cannot set it: a cloned repository must not choose which file is sent as a key.
"""

from __future__ import annotations

import os
import stat
import tomllib
from pathlib import Path
from typing import Any, cast

import yaml

from deskc.events import config_path as yaml_path

KEY_FILE = "anthropic_api_key_file"
VALID_KEYS = (KEY_FILE,)


class SettingsError(ValueError):
    """A user settings file or the key file it names is wrong. The message never holds the key."""


def toml_path() -> Path:
    """The user's settings file, next to ``config.yaml``."""
    return yaml_path().with_name("config.toml")


def _read_toml() -> dict[str, Any]:
    path = toml_path()
    try:
        raw = tomllib.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        raise SettingsError(f"cannot read {path}: {exc.__class__.__name__}") from exc
    except tomllib.TOMLDecodeError as exc:
        # The parser message quotes no line of the file, only a place in it.
        raise SettingsError(f"{path} is not valid TOML: {exc}") from exc
    unknown = [key for key in raw if key not in VALID_KEYS]
    if unknown:
        raise SettingsError(
            f"{path}: {unknown[0]!r} is not a setting. Valid settings: {', '.join(VALID_KEYS)}"
        )
    return raw


def _read_yaml_keys() -> dict[str, Any]:
    path = yaml_path()
    try:
        raw: Any = yaml.safe_load(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise SettingsError(f"cannot read {path}: {exc.__class__.__name__}") from exc
    return cast("dict[str, Any]", raw) if isinstance(raw, dict) else {}


def _setting() -> tuple[object, Path] | None:
    """The value of ``anthropic_api_key_file`` and the file that holds it, or None."""
    in_toml = _read_toml()
    in_yaml = _read_yaml_keys()
    if KEY_FILE in in_toml and KEY_FILE in in_yaml:
        raise SettingsError(
            f"{KEY_FILE} is set in both {toml_path()} and {yaml_path()}. Keep it in one"
        )
    if KEY_FILE in in_toml:
        return in_toml[KEY_FILE], toml_path()
    if KEY_FILE in in_yaml:
        return in_yaml[KEY_FILE], yaml_path()
    return None


def anthropic_api_key_path() -> Path | None:
    """The path of the key file, with ``~`` expanded, or None when the setting is absent.

    deskc never opens the file. Raise ``SettingsError`` if the setting is not a path, the file
    is missing or is not a regular file, or group or others can access it. The message for a
    file that is too open says ``chmod 600 <path>``.
    """
    found = _setting()
    if found is None:
        return None
    value, source = found
    if not isinstance(value, str) or not value.strip():
        raise SettingsError(f"{KEY_FILE} in {source} must be a path, such as ~/.config/deskc/k")
    if value.startswith("sk-"):
        # A pasted key: do not echo it into a message, a log or a terminal.
        raise SettingsError(
            f"{KEY_FILE} in {source} holds a key, not a path. Remove it from the file, "
            "put the key in its own file, and set the path of that file"
        )
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise SettingsError(f"{KEY_FILE} in {source} must be an absolute path or start with ~")
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        raise SettingsError(f"the key file {path} does not exist (set in {source})") from None
    except OSError as exc:
        raise SettingsError(f"cannot read {path}: {exc.__class__.__name__}") from exc
    if not stat.S_ISREG(mode):
        raise SettingsError(f"the key file {path} is not a regular file")
    if os.name != "nt" and mode & 0o077:
        raise SettingsError(f"the key file {path} can be read by others: chmod 600 {path}")
    return path
