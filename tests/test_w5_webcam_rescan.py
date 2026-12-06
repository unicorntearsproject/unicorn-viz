"""Regression: a webcam rescan refreshes the editor when the scan lands.

webcam-01 probes cameras on a background thread, so
``rediscover_webcam_cameras()`` used to return (and the editor kept showing)
the list from before the scan.  Core now tracks the pending scan, exposes
``webcam_scan_pending()``, and refreshes an open webcam editor on the frame
the drop-in adopts the result.  Hermetic: real WebcamSystem, fake GL context,
fake cv2 and /dev nodes, scan job run inline when the test says so.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from unicornviz.app import App
from unicornviz.config import Config

_DROPIN = Path(__file__).resolve().parents[1] / 'drop-ins' / 'webcam-01'
if not (_DROPIN / 'webcam_overlay.py').is_file():
    pytest.skip('webcam-01 drop-in not checked out', allow_module_level=True)
sys.path.insert(0, str(_DROPIN))
pytest.importorskip('cv2')
import webcam_overlay as wo  # noqa: E402


class _FakeCtx:
    def texture(self, *_a, **_kw):
        return SimpleNamespace(write=lambda *a, **k: None, use=lambda *a, **k: None,
                               release=lambda: None, filter=None)

    def program(self, **_kw):
        return {}

    def buffer(self, *_a, **_kw):
        return object()

    def vertex_array(self, *_a, **_kw):
        return object()


class _Cv2:
    CAP_V4L2 = 200

    class VideoCapture:
        def __init__(self, idx, *_a) -> None:
            self.idx = idx

        def isOpened(self) -> bool:
            return self.idx in (0, 2)

        def release(self) -> None:
            pass


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch):
    if sys.platform == 'win32':
        pytest.skip('the V4L2 node scan is Linux-only')
    jobs: list = []
    monkeypatch.setattr(wo, '_CV2', True)
    monkeypatch.setattr(wo, 'cv2', _Cv2, raising=False)
    monkeypatch.setattr(wo, '_scan_camera_identities', lambda: {})
    monkeypatch.setattr(wo, '_camera_model_name', lambda _idx: '')
    monkeypatch.setattr(wo, '_run_in_background', lambda job, _name: jobs.append(job))
    import glob
    monkeypatch.setattr(glob, 'glob', lambda pattern: [f'/dev/video{i}' for i in range(4)]
                        if pattern == '/dev/video*' else [])
    app = App(Config(Path('tests') / '_missing_config_for_tests.toml'))
    app._webcam_system = wo.WebcamSystem(_FakeCtx(), 1920, 1080, {'pip_position': 'hide'})
    pushed: list[list[dict]] = []
    app._overlays = SimpleNamespace(
        webcam_editor_modal_visible=True,
        set_webcam_editor_data=lambda devices, _image: pushed.append(list(devices)),
    )
    return SimpleNamespace(app=app, jobs=jobs, pushed=pushed)


def test_rescan_reports_pending_then_refreshes_editor(rig) -> None:
    app = rig.app
    before = app.vj_api.rediscover_webcam_cameras()
    assert before == []                      # honest: the scan has not run yet
    assert app.vj_api.webcam_scan_pending() is True

    app._frame_webcam(1 / 60)                # scan still probing: nothing yet
    assert rig.pushed == []
    assert app.vj_api.webcam_scan_pending() is True

    for job in rig.jobs:
        job()                                # the discovery thread finishes
    app._frame_webcam(1 / 60)                # render() adopts the result
    assert app.vj_api.webcam_scan_pending() is False
    assert [[d['id'] for d in devs] for devs in rig.pushed] == [[0, 2]]
    assert [d['id'] for d in app.vj_api.list_webcam_cameras()] == [0, 2]

    app._frame_webcam(1 / 60)                # landed once, refreshed once
    assert len(rig.pushed) == 1


def test_closed_editor_is_not_pushed(rig) -> None:
    rig.app._overlays.webcam_editor_modal_visible = False
    rig.app.vj_api.rediscover_webcam_cameras()
    for job in rig.jobs:
        job()
    rig.app._frame_webcam(1 / 60)
    assert rig.app.vj_api.webcam_scan_pending() is False
    assert rig.pushed == []
