"""AudioManager exposes the analyzer's onset refractory (Auto VJ audit AV-8).

auto-vj-01 logs ``getattr(manager, 'refractory_s', 0.0)`` as
``analyzer_refractory_s``.  Only the Analyzer had the property, so the
field read the getattr default on every row.  These tests feed a confident
BPM and check the value arrives, in-process and through the audio helper.
"""
from __future__ import annotations

import importlib.util
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from unicornviz import remote_objects as ro
from unicornviz.audio import process as audio_process
from unicornviz.audio.manager import AudioManager
from unicornviz.config import Config

_FAKE = Path(__file__).resolve().parent / 'fixtures' / 'audio_fake.py'
_MOD = '_audio_fake_fixture'
if _MOD in sys.modules:
    audio_fake = sys.modules[_MOD]
else:
    _spec = importlib.util.spec_from_file_location(_MOD, _FAKE)
    audio_fake = importlib.util.module_from_spec(_spec)
    sys.modules[_MOD] = audio_fake
    _spec.loader.exec_module(audio_fake)

# 70% of a 128 BPM beat period, inside the analyzer's [0.18, 0.50] clamp.
_EXPECTED = 0.70 * 60.0 / 128.0


def _until(pred, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return False


def _manager() -> AudioManager:
    with patch('unicornviz.audio.manager.AudioCapture', audio_fake.FakeCapture):
        return AudioManager(Config())


def test_manager_reports_the_analyzers_refractory_in_process() -> None:
    manager = _manager()
    assert manager.refractory_s == 0.0                    # nothing fed yet
    manager.set_expected_bpm(128.0, 0.9)
    assert manager.refractory_s == pytest.approx(_EXPECTED)
    manager.set_expected_bpm(128.0, 0.1)                  # confidence too low
    assert manager.refractory_s == 0.0


def test_the_drop_in_read_finds_it() -> None:
    """The exact expression auto_vj.py uses must see the live value."""
    manager = _manager()
    manager.set_expected_bpm(128.0, 0.9)
    assert float(getattr(manager, 'refractory_s', 0.0) or 0.0) == pytest.approx(_EXPECTED)


def test_refractory_is_published_from_the_audio_helper() -> None:
    cfg = Config()
    manager = _manager()
    host = ro.RemoteHost.spawn(str(_FAKE), 'build', {'cfg': cfg, 'state': {}},
                               namespace=audio_process.NAMESPACE, module_name=_MOD)
    try:
        ro.attach_shadows(host, {audio_process.MANAGER_PATH: manager},
                          audio_process.POLICIES)
        manager.set_expected_bpm(128.0, 0.9)              # fired to the helper
        assert _until(lambda: manager.refractory_s == pytest.approx(_EXPECTED))
        # The helper's analyzer holds it, not the shadow's own local one.
        assert manager._analyzer.refractory_s == 0.0
    finally:
        host.close()
