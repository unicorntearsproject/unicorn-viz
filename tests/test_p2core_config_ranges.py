"""Range checks for config values that used to fail far from the file.

Core audit 2026-11-25, P2-2 (related values): ``[audio] fft_bands = 0``,
``[demo] effect_duration = -5`` and ``[window] width = 0`` passed
``Config.validate()`` and then crashed or misbehaved at runtime.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from unicornviz.config import Config, ConfigValidationError


def _config(tmp_path: Path, text: str) -> Config:
    path = tmp_path / 'config.toml'
    path.write_text(text, encoding='utf-8')
    return Config(path)


@pytest.mark.parametrize(
    ('text', 'message'),
    [
        ('[audio]\nfft_bands = 0\n', 'audio.fft_bands must be >= 1'),
        ('[audio]\nfft_bands = -4\n', 'audio.fft_bands must be >= 1'),
        ('[demo]\neffect_duration = -5.0\n', 'demo.effect_duration must be > 0'),
        ('[demo]\neffect_duration = 0\n', 'demo.effect_duration must be > 0'),
        ('[window]\nwidth = 0\n', 'window.width must be >= 1'),
        ('[window]\nheight = -1\n', 'window.height must be >= 1'),
    ],
)
def test_out_of_range_values_are_rejected(
    tmp_path: Path, text: str, message: str
) -> None:
    with pytest.raises(ConfigValidationError, match=message):
        _config(tmp_path, text).validate()


def test_cli_override_is_checked_too(tmp_path: Path) -> None:
    cfg = Config(tmp_path / 'absent.toml', overrides={'window': {'width': 0}})
    with pytest.raises(ConfigValidationError, match='window.width must be >= 1'):
        cfg.validate()


def test_smallest_valid_values_pass(tmp_path: Path) -> None:
    _config(
        tmp_path,
        '[audio]\nfft_bands = 1\n[demo]\neffect_duration = 0.5\n'
        '[window]\nwidth = 1\nheight = 1\n',
    ).validate()


def test_defaults_pass(tmp_path: Path) -> None:
    Config(tmp_path / 'absent.toml').validate()
