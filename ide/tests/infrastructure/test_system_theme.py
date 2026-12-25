import subprocess
import sys
from types import SimpleNamespace

import pytest

from dandy_ide.infrastructure.system_theme import gnome, kde
from dandy_ide.infrastructure.system_theme.desktop_command import command_output
from dandy_ide.infrastructure.system_theme.environment import THEME_ENVIRONMENT_KEY, theme_override
from dandy_ide.infrastructure.system_theme.gnome import gnome_prefers_dark
from dandy_ide.infrastructure.system_theme.gtk import GTK_THEME_ENVIRONMENT_KEY
from dandy_ide.infrastructure.system_theme.kde import kde_prefers_dark
from dandy_ide.infrastructure.system_theme.probe import (
    DESKTOP_ENVIRONMENT_KEY,
    detect_theme_mode,
    probe_order,
)

LIGHT_PAPER = "239,240,241"
DARK_PAPER = "49,54,59"


@pytest.fixture(autouse=True)
def clear_cache():
    detect_theme_mode.cache_clear()
    yield
    detect_theme_mode.cache_clear()


def clear_environment(monkeypatch):
    for key in (THEME_ENVIRONMENT_KEY, DESKTOP_ENVIRONMENT_KEY, GTK_THEME_ENVIRONMENT_KEY):
        monkeypatch.delenv(key, raising=False)


def stub_answers(monkeypatch, answers: dict):
    calls: list = []

    def fake_output(arguments):
        joined = " ".join(arguments)
        calls.append(joined)
        for needle, answer in answers.items():
            if needle in joined:
                return answer
        return ""

    monkeypatch.setattr(kde, "command_output", fake_output)
    monkeypatch.setattr(gnome, "command_output", fake_output)
    return calls


def test_kde_light_paper_reads_as_light(monkeypatch):
    stub_answers(monkeypatch, {"kreadconfig": LIGHT_PAPER})
    assert detect_theme_mode() == "light"


def test_kde_dark_paper_reads_as_dark(monkeypatch):
    stub_answers(monkeypatch, {"kreadconfig": DARK_PAPER})
    assert detect_theme_mode() == "dark"


def test_kde_reads_the_modern_reader_before_the_legacy_one(monkeypatch):
    calls = stub_answers(monkeypatch, {"kreadconfig6": LIGHT_PAPER, "kreadconfig5": DARK_PAPER})
    assert detect_theme_mode() == "light"
    assert calls == [
        "kreadconfig6 --file kdeglobals --group Colors:Window --key BackgroundNormal"
    ]


def test_kde_falls_back_to_the_legacy_reader(monkeypatch):
    stub_answers(monkeypatch, {"kreadconfig6": "", "kreadconfig5": DARK_PAPER})
    assert kde_prefers_dark() is True


def test_kde_without_a_parseable_colour_is_no_signal(monkeypatch):
    stub_answers(monkeypatch, {"kreadconfig": "not,a,colour"})
    assert kde_prefers_dark() is None
    assert detect_theme_mode() == "dark"


def test_kde_alpha_channels_do_not_confuse_the_reading(monkeypatch):
    stub_answers(monkeypatch, {"kreadconfig": "239,240,241,255"})
    assert detect_theme_mode() == "light"


def test_gnome_colour_scheme_decides_before_the_theme_name(monkeypatch):
    stub_answers(monkeypatch, {"color-scheme": "'prefer-dark'", "gtk-theme": "'Breeze'"})
    assert gnome_prefers_dark() is True
    stub_answers(monkeypatch, {"color-scheme": "", "gtk-theme": "'Breeze:Dark'"})
    assert gnome_prefers_dark() is True
    stub_answers(monkeypatch, {"color-scheme": "'prefer-light'"})
    assert gnome_prefers_dark() is False
    stub_answers(monkeypatch, {})
    assert gnome_prefers_dark() is None


def test_the_desktop_picks_which_probe_is_trusted_first(monkeypatch):
    assert probe_order({DESKTOP_ENVIRONMENT_KEY: "GNOME"})[0] is gnome_prefers_dark
    assert probe_order({DESKTOP_ENVIRONMENT_KEY: "KDE"})[0] is kde_prefers_dark
    assert probe_order({DESKTOP_ENVIRONMENT_KEY: "cinnamon:GNOME"})[0] is gnome_prefers_dark
    assert probe_order({})[0] is kde_prefers_dark


def test_gnome_settings_beat_the_kde_config_on_gnome(monkeypatch):
    monkeypatch.setenv(DESKTOP_ENVIRONMENT_KEY, "GNOME")
    stub_answers(monkeypatch, {"kreadconfig": LIGHT_PAPER, "color-scheme": "'prefer-dark'"})
    assert detect_theme_mode() == "dark"


def test_the_kde_config_beats_gnome_settings_on_kde(monkeypatch):
    monkeypatch.setenv(DESKTOP_ENVIRONMENT_KEY, "KDE")
    stub_answers(monkeypatch, {"kreadconfig": LIGHT_PAPER, "color-scheme": "'prefer-dark'"})
    assert detect_theme_mode() == "light"


def test_the_environment_override_wins_over_every_probe(monkeypatch):
    monkeypatch.setenv(THEME_ENVIRONMENT_KEY, "LIGHT")
    calls = stub_answers(monkeypatch, {"kreadconfig": DARK_PAPER})
    assert detect_theme_mode() == "light"
    assert calls == []


def test_an_unrecognised_override_is_ignored(monkeypatch):
    monkeypatch.setenv(THEME_ENVIRONMENT_KEY, "sepia")
    stub_answers(monkeypatch, {"kreadconfig": LIGHT_PAPER})
    assert detect_theme_mode() == "light"


def test_theme_override_reads_the_environment_without_probing():
    assert theme_override({THEME_ENVIRONMENT_KEY: " dark "}) == "dark"
    assert theme_override({THEME_ENVIRONMENT_KEY: "light"}) == "light"
    assert theme_override({THEME_ENVIRONMENT_KEY: "follow"}) is None
    assert theme_override({}) is None


def test_a_gtk_theme_name_is_used_when_no_desktop_answers(monkeypatch):
    monkeypatch.setenv(GTK_THEME_ENVIRONMENT_KEY, "Adwaita:dark")
    stub_answers(monkeypatch, {})
    assert detect_theme_mode() == "dark"
    monkeypatch.setenv(GTK_THEME_ENVIRONMENT_KEY, "Adwaita:light")
    detect_theme_mode.cache_clear()
    assert detect_theme_mode() == "light"


def test_a_desktopless_session_defaults_to_dark(monkeypatch):
    clear_environment(monkeypatch)
    stub_answers(monkeypatch, {})
    assert detect_theme_mode() == "dark"


def test_a_desktop_tool_that_fails_is_no_signal(monkeypatch):
    def failing_run(command, **kwargs):
        raise OSError("no such program")

    monkeypatch.setattr(subprocess, "run", failing_run)
    assert kde_prefers_dark() is None
    assert gnome_prefers_dark() is None


def test_a_failing_exit_code_is_no_signal(monkeypatch):
    def failing_run(command, **kwargs):
        return SimpleNamespace(stdout=DARK_PAPER, returncode=1)

    monkeypatch.setattr(subprocess, "run", failing_run)
    assert command_output(("kreadconfig6",)) == ""


def test_the_real_subprocess_call_captures_stdout():
    assert command_output((sys.executable, "--version")).startswith("Python ")
