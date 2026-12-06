"""
TOML configuration loader.

Reads ``config.toml`` from the project root (resolved via
:mod:`unicornviz.paths`) and deep-merges it with built-in defaults so every
key always has a value.  The app works correctly when launched from any
working directory.

Usage::

    cfg = Config()                    # loads APP_ROOT/config.toml
    cfg = Config("my_config.toml")    # path relative to CWD, or absolute

    width  = cfg.get("window", "width", default=1920)
    device = cfg.get("audio", "device", default="")

``get()`` accepts an arbitrary key path and never raises; it returns
*default* when any intermediate key is missing.
"""
from __future__ import annotations

import copy
import tomllib
from pathlib import Path
from typing import Any, Callable

from unicornviz.paths import APP_ROOT


_DEFAULTS: dict[str, Any] = {
    "window": {
        "width": 1920,
        "height": 1080,
        "fullscreen": True,
        "title": "Unicorn Viz",
        "display_index": 0,
        "display_mode": "single",
        "exclude_display_indices": [],
    },
    "demo": {
        "mode": "sequential",
        "effect_duration": 60.0,
        "transition": "shuffle",
        "transition_duration": 1.0,
        "auto_advance": True,
    },
    "audio": {
        "device": "",
        "fft_bands": 512,
        "buffer_seconds": 10.0,  # Large buffer for GPU rendering stalls and resolution flexibility
        # 2026-08-06: reverted to "house" (2026-08-05 briefly defaulted this
        # to "generic" -- a wide/uninformative prior meant to need zero setup
        # like the BPM detector's own no-lock start state). Owner reverted
        # live: "generic" is enabled=False in PROFILES for good reason (its
        # loose targets make for a weak starting point, especially noticeable
        # at the top of a training session before the recommender has
        # converged) and was never meant to be a real analyzer profile in
        # active use, just a startup placeholder -- see AudioManager.__init__.
        "profile": "house",
        "reactivity": 1.0,
        # low: tighter beat response and lower audio-to-visual lag, which is
        # what a VJ rig wants. Raise to "medium"/"high" (or a float in
        # seconds) if a loaded machine starts reporting xruns. Toggleable
        # live from the config editor.
        "latency": "low",
        "prefer_default_input": True,
        "start_timeout_s": 4.0,
        "start_retries": 2,
        "start_retry_backoff_s": 0.5,
        # Automatic source switch is limited to operator-tagged viable sources.
        "auto_fallback_enabled": True,
        "fallback_rms_threshold": 0.0015,
        "fallback_silence_seconds": 6.0,
        "fallback_cooldown_seconds": 8.0,
        "silence_rms_floor": 0.0060,
        "silence_rms_span": 0.045,
    },
    "midi": {
        "device": "",
        "preset": "",    # named preset: "akai_apc_mini_mk2" | "akai_mpk_mini" | "novation_launchcontrol" | "generic" | ""
        "cc_map": {},    # per-CC overrides: {CC_number: param_name} — applied after preset
        "note_map": {},  # per-note overrides: {note_number: action_name} — applied after preset
    },
    "ansi": {
        "ansi_dir_auto": "assets/ansi",
        # Backward compatibility: legacy key kept as fallback.
        "ansi_dir": "assets/ansi",
    },
    "effects": {},
    "splash": {
        "image": "images/unicorn-viz-01.png",
        "duration_audio": 7.0,
        "duration_silent": 4.0,
    },
    "spotify": {
        "now_playing_banner": True,
        "now_playing_banner_hold_s": 10.0,
    },
    "playlist": {
        "sequence": [],
        "start_effect": "Audio Spectrum",
    },
    "render": {
        "internal_scale": 1.0,
        # Render frame cap. 0 follows the display's own vsync; a positive
        # value locks to the nearest whole division of the refresh rate.
        # Default reverted to 0 (2026-09-18): the 30 default (2026-08-08,
        # tuned against one owner Linux box under 4K mirror + webcam load)
        # requested SDL_GL_SetSwapInterval(2) on every session everywhere.
        # On Windows the driver serviced that as a multi-second deferred
        # wait whenever the window had focus -- the graphics-flashing/TV-
        # signal-loss reports traced to this. Still selectable (0/24/30/60
        # on the config editor's Performance tab) for anyone who wants a
        # locked rate; it just is not the default any more.
        "fps_limit": 0,
    },
    "recording": {
        "enabled": True,
        "auto_record": False,
        "directory": "recordings",
        "ffmpeg_path": "ffmpeg",
        "container": "mp4",
        "fps": 60,
        # "auto" probes for a working hardware H.264 encoder once and
        # falls back to software x264 when none is usable.
        "codec": "auto",
        "preset": "veryfast",
        "crf": 18,
        "pixel_format": "yuv420p",
        "capture_audio": True,
        "audio_input_format": "pulse",
        "audio_input_device": "",
        "audio_codec": "aac",
        "audio_bitrate": "192k",
        "filename_prefix": "unicornviz",
        "show_indicator": True,
    },
    "logging": {
        "level": "INFO",
        "directory": "logs",
        "faulthandler": True,      # per-run crash-dump file under directory
        "stall_dump_s": 5.0,       # all-thread dump if a frame hangs this long; 0 = off
    },
    "overlays": {
        "flash_messages": True,
        "hud_auto_hide": True,
        "hud_timeout_s": 60.0,
    },
    "control_room": {
        "enabled": False,
        "display_index": 1,
        "width": 1440,
        "height": 900,
        "show_preview": True,
        "preview_scale": 0.52,
        "theme": "dark",
    },
    # Music-video decks: a DJ deck loaded with a video file draws it as a
    # composite layer at the deck's audibility (videos-01 + dj-mixer-01).
    "video_decks": {
        "enabled": True,
        "postfx_over_video": True,     # draw before the post-FX chain (False: after)
        "cache_window_s": 4.0,         # decoded-frame ring per deck, seconds
        "cache_long_edge": 720,        # cached frame long edge, pixels
        "swap_hold_opacity": 0.9,      # auto-vj: hold scene swaps above this opacity
    },
}


class ConfigValidationError(ValueError):
    """Raised when config values fail validation."""


class ConfigFileError(ConfigValidationError):
    """Raised when the config file is not valid TOML.

    The message is one operator-facing line naming the file, line and column
    (P2-3, audit 2026-11-25: this used to be a raw traceback at startup).
    """


_DISPLAY_MODES = {'single', 'span_included', 'span_all', 'mirror_included', 'mirror_all'}
_DISPLAY_MODE_ALIASES = {
    'span': 'span_included',
    'mirror': 'mirror_included',
}
_DEMO_MODES = {'sequential', 'random'}
# Must cover every transition the engine implements plus its runtime
# aliases — see App._switch_effect's transition_types list, which is the
# authoritative set (validation drift here made valid configs fail to boot).
_TRANSITIONS = {
    'crossfade',
    'smoothfade',
    'scanwipe',
    'scanwipe_x',
    'scanwipe_y',
    'dissolve',
    'zoomblend',
    'radialwipe',
    'lumawipe',
    'stripewipe',
    'anglesweep',
    'glitchsoft',
    'prismsplit',
    'radial',
    'cut',
    'shuffle',
    'random',
}
_AUDIO_LATENCY_LABELS = {'low', 'medium', 'high'}
_LOG_LEVELS = {'DEBUG', 'INFO', 'WARN', 'WARNING', 'ERROR', 'CRITICAL', 'NONE'}
_EXTERNAL_VALIDATORS: dict[
    str,
    Callable[[dict[str, Any]], list[str] | None],
] = {}


def _path_str(path: tuple[str, ...]) -> str:
    return '.'.join(path)


def _is_bool(value: Any) -> bool:
    return type(value) is bool


def _is_int(value: Any) -> bool:
    return type(value) is int


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_type_compatible(value: Any, default: Any) -> bool:
    if isinstance(default, bool):
        return _is_bool(value)
    if isinstance(default, int) and not isinstance(default, bool):
        return _is_int(value)
    if isinstance(default, float):
        return _is_number(value)
    if isinstance(default, str):
        return isinstance(value, str)
    if isinstance(default, list):
        return isinstance(value, list)
    if isinstance(default, dict):
        return isinstance(value, dict)
    return True


def _extra_constraints(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []

    def section(name: str) -> dict[str, Any]:
        # A scalar where a table belongs (`window = 5`) is reported by
        # _collect_type_errors; checking it here raised AttributeError.
        value = data.get(name, {})
        return value if isinstance(value, dict) else {}

    window = section('window')
    demo = section('demo')
    audio = section('audio')
    playlist = section('playlist')
    logging_cfg = section('logging')
    overlays = section('overlays')
    recording = section('recording')
    midi = section('midi')

    display_mode = str(window.get('display_mode', '')).lower()
    display_mode = _DISPLAY_MODE_ALIASES.get(display_mode, display_mode)
    if display_mode not in _DISPLAY_MODES:
        errors.append(
            "window.display_mode must be one of "
            "'single', 'span_included', 'span_all', 'mirror_included', 'mirror_all' "
            "(legacy aliases span/mirror are also accepted)"
        )

    demo_mode = str(demo.get('mode', '')).lower()
    if demo_mode not in _DEMO_MODES:
        errors.append("demo.mode must be 'sequential' or 'random'")

    transition = str(demo.get('transition', '')).lower()
    if transition not in _TRANSITIONS:
        errors.append(
            'demo.transition has unsupported value '
            f"{transition!r}; see docs/configuration.md for allowed values"
        )

    latency = audio.get('latency', 'high')
    if isinstance(latency, str):
        if latency.strip().lower() not in _AUDIO_LATENCY_LABELS:
            errors.append(
                "audio.latency must be 'low', 'medium', 'high', "
                'or a positive number of seconds'
            )
    elif not _is_number(latency):
        errors.append(
            "audio.latency must be 'low', 'medium', 'high', "
            'or a positive number of seconds'
        )

    for key in (
        'reactivity',
        'buffer_seconds',
        'start_timeout_s',
        'start_retry_backoff_s',
        'fallback_rms_threshold',
        'fallback_silence_seconds',
        'fallback_cooldown_seconds',
        'silence_rms_floor',
        'silence_rms_span',
    ):
        value = audio.get(key)
        if value is not None and _is_number(value) and float(value) < 0.0:
            errors.append(f'audio.{key} must be >= 0')

    # Values validation used to accept that fail later, far from the file
    # (core audit 2026-11-25, P2-2): fft_bands = 0 raises in numpy's FFT,
    # a window side of 0 cannot be created, and a negative effect_duration
    # advances the playlist on every frame.
    fft_bands = audio.get('fft_bands')
    if _is_int(fft_bands) and fft_bands < 1:
        errors.append('audio.fft_bands must be >= 1')
    for key in ('width', 'height'):
        value = window.get(key)
        if _is_int(value) and value < 1:
            errors.append(f'window.{key} must be >= 1')
    effect_duration = demo.get('effect_duration')
    if _is_number(effect_duration) and float(effect_duration) <= 0.0:
        errors.append('demo.effect_duration must be > 0')

    start_retries = audio.get('start_retries')
    if start_retries is not None and (_is_int(start_retries) and start_retries < 0):
        errors.append('audio.start_retries must be >= 0')

    sequence = playlist.get('sequence', [])
    if isinstance(sequence, list) and any(not isinstance(item, str) for item in sequence):
        errors.append('playlist.sequence must contain only strings')

    excludes = window.get('exclude_display_indices', [])
    if isinstance(excludes, list) and any(not _is_int(item) for item in excludes):
        errors.append('window.exclude_display_indices must contain only integers')

    level = str(logging_cfg.get('level', '')).upper()
    if level not in _LOG_LEVELS:
        errors.append(
            'logging.level must be one of '
            "'DEBUG', 'INFO', 'WARN', 'WARNING', 'ERROR', 'CRITICAL', 'NONE'"
        )

    video_decks = data.get('video_decks', {})
    if isinstance(video_decks, dict):
        cw = video_decks.get('cache_window_s')
        if cw is not None and (not _is_number(cw) or float(cw) <= 0.0):
            errors.append('video_decks.cache_window_s must be a number > 0')
        edge = video_decks.get('cache_long_edge')
        if edge is not None and (not _is_int(edge) or int(edge) < 16):
            errors.append('video_decks.cache_long_edge must be an integer >= 16')
        hold = video_decks.get('swap_hold_opacity')
        if hold is not None and (not _is_number(hold) or not 0.0 <= float(hold) <= 1.0):
            errors.append('video_decks.swap_hold_opacity must be between 0 and 1')

    stall_dump = logging_cfg.get('stall_dump_s')
    if stall_dump is not None and (not _is_number(stall_dump) or float(stall_dump) < 0.0):
        errors.append('logging.stall_dump_s must be a number >= 0 (0 disables the stall dump)')

    hud_timeout = overlays.get('hud_timeout_s')
    if _is_number(hud_timeout) and float(hud_timeout) < 0.0:
        errors.append('overlays.hud_timeout_s must be >= 0')

    fps = recording.get('fps')
    if _is_int(fps) and fps <= 0:
        errors.append('recording.fps must be > 0')

    crf = recording.get('crf')
    if _is_int(crf) and not (0 <= crf <= 51):
        errors.append('recording.crf must be between 0 and 51')

    for map_key in ('cc_map', 'note_map'):
        mapping = midi.get(map_key, {})
        if isinstance(mapping, dict):
            for key, value in mapping.items():
                try:
                    int(key)
                except Exception:
                    errors.append(f'midi.{map_key} keys must be integer-like')
                    break
                if not isinstance(value, str):
                    errors.append(f'midi.{map_key} values must be strings')
                    break

    return errors


def _collect_type_errors(
    data_node: Any,
    defaults_node: Any,
    path: tuple[str, ...] = (),
) -> list[str]:
    errors: list[str] = []
    if isinstance(defaults_node, dict):
        if not isinstance(data_node, dict):
            errors.append(
                f"{_path_str(path) or '<root>'} must be a table/object"
            )
            return errors
        for key, default_value in defaults_node.items():
            if key not in data_node:
                # Defaults guarantee this in normal flow, but keep guard anyway.
                continue
            value = data_node[key]
            key_path = (*path, key)
            if isinstance(default_value, dict):
                errors.extend(_collect_type_errors(value, default_value, key_path))
                continue
            if not _is_type_compatible(value, default_value):
                expected = type(default_value).__name__
                actual = type(value).__name__
                errors.append(
                    f'{_path_str(key_path)} must be {expected}, got {actual}'
                )
    return errors


def register_config_validator(
    name: str,
    validator: Callable[[dict[str, Any]], list[str] | None],
) -> None:
    """Register an external config validator.

    External validators are intended for optional drop-ins. They receive the
    merged config dict and should return a list of human-readable errors.
    """
    key = str(name).strip()
    if not key:
        raise ValueError('validator name must be non-empty')
    _EXTERNAL_VALIDATORS[key] = validator


def _deep_merge(base: dict, override: dict) -> dict:
    """``base`` overlaid with ``override``, sharing no mutable state with either.

    Nested dicts and lists are copied, so mutating the result (``set_override``
    writes in place) can never change the module-level ``_DEFAULTS``, the parsed
    config.toml, or a caller's overrides dict (audit 2026-09-30, P2-1).
    """
    result = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = copy.deepcopy(v)
    return result


class Config:
    def __init__(self, path: str | Path = APP_ROOT / 'config.toml', overrides: dict[str, Any] | None = None) -> None:
        self._data = copy.deepcopy(_DEFAULTS)
        # What config.toml itself sets, apart from built-in defaults and CLI
        # overrides: the config menu copies these (and only these) into its
        # saved settings as the file is phased out (see file_value()).
        self._file_data: dict[str, Any] = {}
        p = Path(path)
        if p.exists():
            with p.open("rb") as f:
                try:
                    user = tomllib.load(f)
                except tomllib.TOMLDecodeError as exc:
                    # str(exc) is "<problem> (at line L, column C)" on every
                    # supported Python (3.11+).
                    raise ConfigFileError(
                        f'{p.resolve()}: not valid TOML: {exc}. Nothing was changed; '
                        'fix the file and start again.'
                    ) from exc
            self._data = _deep_merge(self._data, user)
            self._file_data = copy.deepcopy(user)      # what the file says, never the live data
        if overrides:
            self._data = _deep_merge(self._data, overrides)

    def validate(self) -> None:
        """Validate merged config and raise on invalid values.

        Validation focuses on built-in sections under `_DEFAULTS`.
        Unknown drop-in sections remain allowed and are not rejected.
        """
        errors: list[str] = []
        errors.extend(_collect_type_errors(self._data, _DEFAULTS))
        errors.extend(_extra_constraints(self._data))
        for name, validator in sorted(_EXTERNAL_VALIDATORS.items()):
            try:
                result = validator(self._data)
            except Exception as exc:
                errors.append(f'external validator {name!r} failed: {exc}')
                continue
            if result is None:
                continue
            if isinstance(result, str):
                errors.append(f'{name}: {result}')
                continue
            if isinstance(result, (list, tuple)):
                errors.extend(f'{name}: {str(msg)}' for msg in result)
                continue
            errors.append(
                f'external validator {name!r} returned unsupported type '
                f'{type(result).__name__}'
            )
        if errors:
            lines = ['Configuration validation failed:']
            lines.extend(f'  - {err}' for err in errors)
            raise ConfigValidationError('\n'.join(lines))

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def set_override(self, section: str, key: str, value: Any) -> None:
        """Override one already-validated value in memory.

        For settings the config editor persists to runtime state and applies
        at the next launch (e.g. ``[audio] latency``), applied before the
        subsystem that reads them is constructed. Deliberately does not touch
        ``config.toml`` -- the owner's file is theirs, and runtime state is
        the right home for a runtime choice.
        """
        bucket = self._data.get(section)
        if not isinstance(bucket, dict):
            # A drop-in section the owner never wrote: create it so the
            # drop-in's ``cfg.get(section, default={})`` sees the override.
            bucket = {}
            self._data[section] = bucket
        # A dotted key is a nested table (``web_api.enabled`` is
        # [spotify.web_api] enabled): set just that leaf, never replace
        # the table and lose its sibling keys.
        *parents, leaf = str(key).split('.')
        for part in parents:
            child = bucket.get(part)
            if not isinstance(child, dict):
                child = {}
                bucket[part] = child
            bucket = child
        bucket[leaf] = value

    def file_value(self, *keys: str, default: Any = None) -> Any:
        """The value config.toml itself sets at ``keys`` -- not a built-in
        default, CLI flag or in-memory override -- else ``default``."""
        node: Any = self._file_data
        for k in keys:
            if not isinstance(node, dict) or k not in node:
                return default
            node = node[k]
        return node

    def get(self, *keys: str, default: Any = None) -> Any:
        node = self._data
        for k in keys:
            if not isinstance(node, dict) or k not in node:
                return default
            node = node[k]
        return node
