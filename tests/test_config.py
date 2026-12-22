"""The user's ``config.toml``: the key file path, its mode, and that the key never leaks."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from deskc import config
from deskc.events import config_path
from deskc.spaces import ConfigError, parse_config

SENTINEL = "sk-ant-SENTINEL-do-not-leak-0123456789"


def write_settings(line: str) -> None:
    config.toml_path().parent.mkdir(parents=True, exist_ok=True)
    config.toml_path().write_text(line + "\n")


def key_file(tmp_path: Path, mode: int = 0o600) -> Path:
    path = tmp_path / "anthropic.key"
    path.write_text(SENTINEL + "\n")
    path.chmod(mode)
    return path


def test_no_setting_gives_none() -> None:
    assert config.anthropic_api_key_path() is None


def test_a_private_file_is_accepted(tmp_path: Path) -> None:
    path = key_file(tmp_path)
    write_settings(f'anthropic_api_key_file = "{path}"')
    assert config.anthropic_api_key_path() == path


def test_a_leading_tilde_is_expanded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    key_file(tmp_path)
    write_settings('anthropic_api_key_file = "~/anthropic.key"')
    assert config.anthropic_api_key_path() == tmp_path / "anthropic.key"


@pytest.mark.skipif(os.name == "nt", reason="modes are POSIX")
@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604, 0o660])
def test_a_file_others_can_access_is_refused(tmp_path: Path, mode: int) -> None:
    path = key_file(tmp_path, mode)
    write_settings(f'anthropic_api_key_file = "{path}"')
    with pytest.raises(config.SettingsError, match=f"chmod 600 {path}"):
        config.anthropic_api_key_path()


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    write_settings(f'anthropic_api_key_file = "{tmp_path}/nope.key"')
    with pytest.raises(config.SettingsError, match="does not exist"):
        config.anthropic_api_key_path()


def test_a_pasted_key_is_refused_and_not_echoed() -> None:
    write_settings(f'anthropic_api_key_file = "{SENTINEL}"')
    with pytest.raises(config.SettingsError) as caught:
        config.anthropic_api_key_path()
    assert SENTINEL not in str(caught.value)


def test_an_unknown_key_names_the_file_and_the_valid_keys() -> None:
    write_settings('colour = "red"')
    with pytest.raises(config.SettingsError, match=r"config\.toml.*anthropic_api_key_file"):
        config.anthropic_api_key_path()


def test_the_same_key_in_both_files_names_both(tmp_path: Path) -> None:
    path = key_file(tmp_path)
    write_settings(f'anthropic_api_key_file = "{path}"')
    config_path().write_text(json.dumps({"anthropic_api_key_file": str(path)}))
    with pytest.raises(config.SettingsError, match=r"config\.toml.*config\.yaml"):
        config.anthropic_api_key_path()


def test_the_yaml_file_alone_still_works(tmp_path: Path) -> None:
    path = key_file(tmp_path)
    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().write_text(json.dumps({"anthropic_api_key_file": str(path)}))
    assert config.anthropic_api_key_path() == path


@pytest.mark.parametrize(
    "text",
    [
        'anthropic_api_key_file = "~/k"\n',
        '[settings]\nanthropic_api_key_file = "~/k"\n',
    ],
)
def test_a_repository_file_cannot_set_the_key_file(text: str) -> None:
    with pytest.raises(ConfigError, match=r"config\.toml"):
        parse_config(text)


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "deskc", *args],
        capture_output=True,
        text=True,
        check=False,
        env=os.environ.copy(),
    )


def test_cli_get_prints_only_the_path(tmp_path: Path) -> None:
    path = key_file(tmp_path)
    write_settings(f'anthropic_api_key_file = "{path}"')
    done = run_cli("config", "get", "anthropic_api_key_path")
    assert (done.returncode, done.stdout) == (0, f"{path}\n")
    assert SENTINEL not in done.stdout + done.stderr


def test_cli_get_fails_with_the_reason_on_stderr(tmp_path: Path) -> None:
    unset = run_cli("config", "get", "anthropic_api_key_path")
    assert (unset.returncode, unset.stdout) == (1, "")
    assert "not set" in unset.stderr
    path = key_file(tmp_path, 0o644)
    write_settings(f'anthropic_api_key_file = "{path}"')
    unsafe = run_cli("config", "get", "anthropic_api_key_path")
    assert (unsafe.returncode, unsafe.stdout) == (1, "")
    assert f"chmod 600 {path}" in unsafe.stderr


def test_cli_check_says_what_is_set_and_never_prints_the_key(tmp_path: Path) -> None:
    path = key_file(tmp_path)
    write_settings(f'anthropic_api_key_file = "{path}"')
    good = run_cli("config", "check")
    assert good.returncode == 0
    assert str(path) in good.stdout
    path.chmod(0o644)
    bad = run_cli("config", "check")
    assert bad.returncode == 1
    assert f"chmod 600 {path}" in bad.stdout
    assert SENTINEL not in good.stdout + good.stderr + bad.stdout + bad.stderr
