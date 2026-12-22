"""The user's own settings: ``~/.config/deskc/config.toml``, and ``config.yaml`` for ``on_event``.

```toml
anthropic_api_key_file = "~/.config/deskc/anthropic.key"

[model]
default = "claude-sonnet-5-6"
explain = "claude-haiku-5-5"
```

The setting is a path to a file. It is never the key. deskc does not read the key file: it checks
the path and its mode, and gives the path to the tool that needs the key. A repository's
``deskc.toml`` cannot set it: a cloned repository must not choose which file is sent as a key.

``[model]`` is the model a tool uses when it has no choice of its own: ``default``, and one
optional name per task. See ``model()``. A repository's ``deskc.toml`` cannot set it.

Keys and tokens that a tool needs in its environment go in ``~/.config/deskc/env.toml``, one
``NAME = "value"`` per line. ``deskc env run -- <tool>`` adds them to that tool's environment.
Nothing here returns all the values at once, and no message holds a value.
"""

from __future__ import annotations

import os
import re
import stat
import sys
import tomllib
from pathlib import Path
from typing import Any, cast

import yaml

from deskc.events import config_path as yaml_path

KEY_FILE = "anthropic_api_key_file"
MODEL_TABLE = "model"
VALID_KEYS = (KEY_FILE, MODEL_TABLE)

# Read from https://platform.claude.com/docs/en/about-claude/models/overview on 2026-12-22.
# It can be out of date: an id that is not here is warned about, never refused.
KNOWN_MODELS = (
    "claude-fable-5-2",
    "claude-opus-5-6",
    "claude-sonnet-5-6",
    "claude-haiku-5-5",
    "claude-opus-5-5",
    "claude-sonnet-5-5",
)
_warned: set[str] = set()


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
    _check_model_table(raw.get(MODEL_TABLE), path)
    return raw


def _check_model_table(table: object, path: Path) -> None:
    """Raise ``SettingsError`` unless ``[model]`` is a table of non-empty strings."""
    if table is None:
        return
    if not isinstance(table, dict):
        raise SettingsError(f'{path}: model must be a table: [model] default = "<id>"')
    for key, value in cast("dict[str, object]", table).items():
        if not isinstance(value, str) or not value.strip():
            raise SettingsError(f"{path}: model.{key} must be a non-empty string")


def warn_unknown_model(model_id: str) -> None:
    """Print one warning to stderr per process for an id that is not in ``KNOWN_MODELS``."""
    if model_id in KNOWN_MODELS or model_id in _warned:
        return
    _warned.add(model_id)
    sys.stderr.write(
        f"deskc: warning: model {model_id!r} is not in deskc's list, it may still be valid; "
        "the list can be out of date\n"
    )


def model_settings() -> dict[str, str]:
    """The ``[model]`` table of ``config.toml`` (``default`` and task names), or ``{}``.

    Raise ``SettingsError`` if the table or a value is wrong. Model ids are not secrets.
    """
    table = _read_toml().get(MODEL_TABLE)
    return dict(cast("dict[str, str]", table)) if table else {}


def model(task: str | None = None) -> str | None:
    """The model id for ``task``, else the ``default``, else None.

    Precedence: a tool's own explicit choice beats both. The tool decides, and deskc only
    supplies the fallback. An id that is not in ``KNOWN_MODELS`` prints one warning to stderr
    per process, and is still returned. Raise ``SettingsError`` if ``config.toml`` is wrong.
    """
    found = model_settings()
    chosen = found.get(task) if task is not None else None
    chosen = chosen or found.get("default")
    if chosen is not None:
        warn_unknown_model(chosen)
    return chosen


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


ENV_NAME = re.compile(r"[A-Z_][A-Z0-9_]*")
API_KEY_ENV = "ANTHROPIC_API_KEY"


def env_path() -> Path:
    """The user's env file, next to ``config.toml``."""
    return toml_path().with_name("env.toml")


def _parse_env(text: str, path: Path) -> dict[str, str]:
    """The top-level ``NAME = "value"`` pairs of ``text``. An error never holds a value."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        # Report only the place: the parser text is not trusted to leave the value out.
        found = re.search(r"line (\d+)", str(exc))
        where = f" line {found.group(1)}" if found else ""
        raise SettingsError(f"{path}{where} is not valid TOML") from None
    for name, value in raw.items():
        if not ENV_NAME.fullmatch(name):
            raise SettingsError(f"{path}: the name {name!r} must be A-Z, 0-9 and _")
        if not isinstance(value, str):
            raise SettingsError(f'{path}: {name} must be a string, as in {name} = "..."')
    return cast("dict[str, str]", raw)


def _read_env() -> dict[str, str]:
    """The env file as a dict, or ``{}`` when it is missing. Private: it holds every value."""
    path = env_path()
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise SettingsError(f"cannot read {path}: {exc.__class__.__name__}") from exc
    if not stat.S_ISREG(mode):
        raise SettingsError(f"the env file {path} is not a regular file")
    if os.name != "nt" and mode & 0o077:
        raise SettingsError(f"the env file {path} can be read by others: chmod 600 {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SettingsError(f"cannot read {path}: {exc.__class__.__name__}") from exc
    return _parse_env(text, path)


def env_names() -> list[str]:
    """The names in the env file, in file order. Raise ``SettingsError`` if the file is wrong."""
    return list(_read_env())


def get_env(name: str) -> str | None:
    """The value of ``name`` in the env file, or None. For a tool that is started by a person.

    Never log the result. Raise ``SettingsError`` if the file is too open or has a bad line.
    """
    return _read_env().get(name)


def run_environment() -> dict[str, str]:
    """The current environment plus the env file. For ``deskc env run`` only: never log it."""
    return {**os.environ, **_read_env()}
