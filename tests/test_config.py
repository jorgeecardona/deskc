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


# DK-35: the env file


ENV_SENTINEL = "SENTINEL-env-value-do-not-leak-4455667788"


def write_env(text: str, mode: int = 0o600) -> Path:
    path = config.env_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)
    return path


def test_the_parser_reads_names_strings_and_skips_comments() -> None:
    write_env(f'# a comment\n\nA_KEY = "{ENV_SENTINEL}"\nQ1 = \'x=y "z"\'\nEMPTY = ""\n')
    assert config.env_names() == ["A_KEY", "Q1", "EMPTY"]
    assert config.get_env("A_KEY") == ENV_SENTINEL
    assert config.get_env("Q1") == 'x=y "z"'
    assert config.get_env("EMPTY") == ""
    assert config.get_env("NOPE") is None


def test_a_missing_env_file_is_empty() -> None:
    assert config.env_names() == []
    assert config.get_env("A") is None


def test_a_toml_syntax_error_names_the_file_and_line_but_not_the_value() -> None:
    path = write_env(f'GOOD = "1"\n# c\nA_KEY = "{ENV_SENTINEL}\\q"\n')
    with pytest.raises(config.SettingsError) as caught:
        config.env_names()
    assert f"{path} line 3" in str(caught.value)
    assert ENV_SENTINEL not in str(caught.value)


@pytest.mark.parametrize(
    ("bad", "key"),
    [
        (f'lower = "{ENV_SENTINEL}"', "lower"),
        (f"A_KEY = 5\nOTHER = '{ENV_SENTINEL}'", "A_KEY"),
        (f'[TABLE]\nA = "{ENV_SENTINEL}"', "TABLE"),
        (f'A_LIST = ["{ENV_SENTINEL}"]', "A_LIST"),
    ],
)
def test_a_bad_name_or_a_non_string_names_the_key_but_not_the_value(bad: str, key: str) -> None:
    path = write_env(bad + "\n")
    with pytest.raises(config.SettingsError) as caught:
        config.env_names()
    assert str(path) in str(caught.value)
    assert key in str(caught.value)
    assert ENV_SENTINEL not in str(caught.value)


ONE_LINER = (
    "printf 'A_KEY = \"%s\"\\n' "
    '"$(printf %s "$KEY" | sed \'s/\\\\/\\\\\\\\/g; s/"/\\\\"/g\')" >> "$P"'
)


def test_the_one_liner_of_the_readme_writes_a_line_that_reads_back() -> None:
    value = 'p"a\\ss\tword-' + ENV_SENTINEL
    path = config.env_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["install", "-m", "600", "/dev/null", str(path)], check=True)  # noqa: S603, S607
    env = {**os.environ, "KEY": value, "P": str(path)}
    subprocess.run(["bash", "-c", ONE_LINER], check=True, env=env)  # noqa: S603, S607
    assert config.get_env("A_KEY") == value


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604])
def test_an_env_file_open_to_others_is_refused(mode: int) -> None:
    path = write_env(f'A = "{ENV_SENTINEL}"\n', mode)
    with pytest.raises(config.SettingsError, match=f"chmod 600 {path}") as caught:
        config.env_names()
    assert ENV_SENTINEL not in str(caught.value)


def test_mode_600_is_accepted() -> None:
    write_env('A = "1"\n', 0o600)
    assert config.env_names() == ["A"]


def test_cli_list_prints_names_only() -> None:
    write_env(f'A_KEY = "{ENV_SENTINEL}"\nB_TOKEN = "2"\n')
    write_settings('anthropic_api_key_file = "~/k"')
    done = run_cli("config", "list")
    assert done.returncode == 1  # the key file named in the setting does not exist
    assert ENV_SENTINEL not in done.stdout + done.stderr


def test_cli_list_names_the_setting_and_the_env_names(tmp_path: Path) -> None:
    write_env(f'A_KEY = "{ENV_SENTINEL}"\nB_TOKEN = "2"\n')
    write_settings(f'anthropic_api_key_file = "{key_file(tmp_path)}"')
    done = run_cli("config", "list")
    assert (done.returncode, done.stdout) == (0, "A_KEY\nB_TOKEN\nanthropic_api_key_file\n")
    assert ENV_SENTINEL not in done.stdout + done.stderr


def test_cli_get_says_set_or_not_set_with_the_exit_code() -> None:
    write_env(f'A_KEY = "{ENV_SENTINEL}"\n')
    yes = run_cli("config", "get", "A_KEY")
    no = run_cli("config", "get", "OTHER")
    assert (yes.returncode, yes.stdout) == (0, "set\n")
    assert (no.returncode, no.stdout) == (1, "not set\n")
    assert ENV_SENTINEL not in yes.stdout + yes.stderr + no.stdout + no.stderr
    assert run_cli("config", "get", "lower").returncode == 2


def test_cli_error_for_a_bad_env_file_has_no_value() -> None:
    write_env(f"bad {ENV_SENTINEL}\n")
    done = run_cli("config", "get", "A")
    assert done.returncode == 1
    assert "line 1" in done.stderr
    assert ENV_SENTINEL not in done.stdout + done.stderr


def run_env(*args: str) -> subprocess.CompletedProcess[str]:
    return run_cli("env", "run", "--", *args)


def test_env_run_passes_the_value_and_the_exit_code() -> None:
    write_env(f'A_KEY = "{ENV_SENTINEL}"\n')
    code = "import os, sys; print(len(os.environ['A_KEY'])); sys.exit(7)"
    done = run_env(sys.executable, "-c", code)
    assert (done.returncode, done.stdout) == (7, f"{len(ENV_SENTINEL)}\n")


def test_env_run_does_not_inject_the_key_file_setting(tmp_path: Path) -> None:
    write_settings(f'anthropic_api_key_file = "{key_file(tmp_path)}"')
    code = "import os; print('ANTHROPIC_API_KEY' in os.environ)"
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "deskc", "env", "run", "--", sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert done.stdout == "False\n"


def test_env_run_refuses_an_open_file_and_a_missing_command() -> None:
    write_env(f'A = "{ENV_SENTINEL}"\n', 0o644)
    done = run_env(sys.executable, "-c", "print(1)")
    assert done.returncode == 1
    assert (done.stdout, "chmod 600" in done.stderr) == ("", True)
    config.env_path().chmod(0o600)
    gone = run_env("deskc-no-such-command")
    assert gone.returncode == 127
    assert ENV_SENTINEL not in gone.stdout + gone.stderr


def test_check_reports_the_env_file_and_that_it_wins(tmp_path: Path) -> None:
    path = key_file(tmp_path)
    write_settings(f'anthropic_api_key_file = "{path}"')
    write_env(f'ANTHROPIC_API_KEY = "{ENV_SENTINEL}"\n')
    done = run_cli("config", "check")
    assert done.returncode == 0
    assert "env file wins" in done.stdout
    assert str(config.env_path()) in done.stdout
    get = run_cli("config", "get", "anthropic_api_key_path")
    assert get.stdout == f"{path}\n"
    config.env_path().chmod(0o644)
    bad = run_cli("config", "check")
    assert bad.returncode == 1
    assert f"chmod 600 {config.env_path()}" in bad.stdout
    assert ENV_SENTINEL not in done.stdout + done.stderr + bad.stdout + bad.stderr


def test_a_repository_cannot_hold_an_env_table() -> None:
    for text in ('[env]\nA = "1"\n', '[settings.env]\nA = "1"\n', '[settings]\nenv = "~/e"\n'):
        with pytest.raises(ConfigError, match="env cannot be set in a repository"):
            parse_config(text)


MODEL_TOML = '[model]\ndefault = "claude-sonnet-5-6"\nexplain = "claude-haiku-5-5"\n'


def test_model_default_per_task_and_none() -> None:
    assert config.model() is None
    assert config.model("explain") is None
    write_settings(MODEL_TOML)
    assert config.model() == "claude-sonnet-5-6"
    assert config.model("explain") == "claude-haiku-5-5"
    assert config.model("other") == "claude-sonnet-5-6"


def test_model_task_without_default() -> None:
    write_settings('[model]\nexplain = "claude-haiku-5-5"\n')
    assert (config.model("explain"), config.model(), config.model("x")) == (
        "claude-haiku-5-5",
        None,
        None,
    )


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("[model]\ndefault = 5\n", "model.default"),
        ('[model]\nexplain = ""\n', "model.explain"),
        ('[model]\ndefault = ["a"]\n', "model.default"),
        ('model = "x"\n', "model must be a table"),
    ],
)
def test_model_bad_types_name_the_file_and_key(text: str, key: str) -> None:
    write_settings(text)
    with pytest.raises(config.SettingsError, match=key) as err:
        config.model()
    assert "config.toml" in str(err.value)


def test_cli_get_model_found_and_not_found() -> None:
    write_settings(MODEL_TOML)
    found = run_cli("config", "get", "model.default")
    assert (found.returncode, found.stdout) == (0, "claude-sonnet-5-6\n")
    task = run_cli("config", "get", "model.explain")
    assert (task.returncode, task.stdout) == (0, "claude-haiku-5-5\n")
    missing = run_cli("config", "get", "model.other")
    assert (missing.returncode, missing.stdout) == (1, "")
    assert "model.other is not set" in missing.stderr


def test_cli_list_and_check_show_models() -> None:
    write_settings(MODEL_TOML)
    listed = run_cli("config", "list")
    assert "model.default = claude-sonnet-5-6" in listed.stdout
    assert "model.explain = claude-haiku-5-5" in listed.stdout
    checked = run_cli("config", "check")
    assert checked.returncode == 0
    assert "default = claude-sonnet-5-6" in checked.stdout
    assert checked.stderr == ""


def test_unknown_model_warns_once_and_exits_zero() -> None:
    write_settings('[model]\ndefault = "my-model"\nexplain = "my-model"\n')
    checked = run_cli("config", "check")
    assert checked.returncode == 0
    assert checked.stderr.count("not in deskc's list") == 1
    assert "may still be valid" in checked.stderr


def test_model_function_warns_once_per_process(capsys: pytest.CaptureFixture[str]) -> None:
    config._warned.clear()  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    write_settings('[model]\ndefault = "my-model"\n')
    assert (config.model(), config.model("x")) == ("my-model", "my-model")
    assert capsys.readouterr().err.count("not in deskc's list") == 1


def test_a_repository_cannot_set_the_model() -> None:
    for text in ('[model]\ndefault = "x"\n', '[settings]\nmodel = "x"\n'):
        with pytest.raises(ConfigError, match="must not choose what model"):
            parse_config(text)
