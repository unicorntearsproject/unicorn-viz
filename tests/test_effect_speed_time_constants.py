"""P2-1 (audit 2026-11-26, effects and projectM): no effect jumps on a speed change.

``unicornviz.effects.base.apply_speed`` rescales ``effect.time`` so that
``time * (SPEED_TIME_BIAS + SPEED_TIME_SCALE * speed)`` stays put.  The
defaults (0 / 1) suit a shader phase of ``iTime * iSpeed``.  Effects whose
shader uses ``iTime * (a + b * iSpeed)`` must declare ``a`` / ``b``; effects
whose motion is integrated on the CPU (rides, 2.0 flying, ukiyo-e, games,
projectM, ...) must declare 1 / 0 so their clock is left alone.  Before this
fix no pack declared them, so the first group hard-cut and the second jumped.

``PHASE`` below is the reviewed classification of every discovered effect:
a new effect fails ``test_every_effect_is_classified`` until someone reads its
shader and update code and adds a row.  ``MIXED`` lists effects that combine
several speed forms; their row holds the dominant visible term and the rest
of the picture still steps on a speed change.
"""
from __future__ import annotations

import types

import numpy as np
import pytest

from unicornviz.effects.base import AudioData, apply_speed
from unicornviz.effects.registry import get_effects

# Phase forms.
DEFAULT = (0.0, 1.0)    # iTime * iSpeed (core defaults; nothing declared)
CPU = (1.0, 0.0)        # CPU-integrated / speed-independent time
NO_SPEED = None         # no 'speed' parameter: apply_speed is a no-op

#: class name -> real phase form (bias, scale), or NO_SPEED.
PHASE: dict[str, tuple[float, float] | None] = {
    # core
    'AudioBassMachine': CPU,
    'AudioCentroid': DEFAULT,
    'AudioChromogram': (0.4, 0.3),
    'AudioSine': CPU,
    'AudioSpectrogram': DEFAULT,
    'AudioSpectrum': NO_SPEED,
    'AudioTracks': DEFAULT,
    'AudioWaveforms': CPU,
    # effects-cosmic
    'AlienInvasion': NO_SPEED,
    'BlackHoleCathedral': DEFAULT,
    'Cosmos': (0.2, 0.8),
    'SunShip3000': (0.6, 0.5),
    'WaveyGravy': (0.35, 0.9),
    # effects-feature
    'HexyStars': DEFAULT,
    'Metaballs': DEFAULT,
    'RainbowTrance': (0.42, 0.70),
    # effects-flying
    'AsteroidRun': CPU,
    'BassHammer': (0.6, 0.9),
    'CanyonRun': CPU,
    'CloudBounce': (0.25, 0.35),
    'CloudSurfer': CPU,
    'NebulaDrift': CPU,
    'PortalFlight': CPU,
    'SpaceDance': (0.3, 0.4),
    'SpaceTunnel': (0.5, 0.8),
    'VectorHallway': (0.6, 0.7),
    'WarpDrive': CPU,
    'WingsuitDive': CPU,
    # effects-games
    'Breakout': DEFAULT,
    'DonkeyKong': CPU,
    'Frogger': CPU,
    'Galaga': CPU,
    'Joust': CPU,
    'MarbleMadness': CPU,
    'MarioKart': CPU,
    'MissileCommand': CPU,
    'NeonPac': CPU,
    'QBert': CPU,
    'SuperMario': CPU,
    'Tetris': CPU,
    # effects-holiday
    'America250': DEFAULT,
    # effects-immersive
    'CathedralOfBass': (1.2, 1.0),
    'Tunnel': DEFAULT,
    'Wormhole': DEFAULT,
    # effects-new (everything integrated in update())
    'CrystalBreaker': CPU,
    'Gearworks': CPU,
    'IrisGate': CPU,
    'JellyfishBallroom': CPU,
    'MainStage': CPU,
    'MandalaBloom': CPU,
    'MidnightDrop': CPU,
    'OpArt': CPU,
    'Pulsar': CPU,
    'RibbonDancers': CPU,
    'SerpentArena': CPU,
    'SunsetStrip': CPU,
    'Tesseract': CPU,
    'Twister': CPU,
    'VoltagePinball': CPU,
    'MoonDragon': CPU,
    'Motherboard': CPU,
    'SkyscraperRun': CPU,
    'Totality': CPU,
    'WallOfSound': CPU,
    'GasGiant': CPU,
    'Harmonograph': CPU,
    'LanternRiver': CPU,
    'Midway': CPU,
    'Mixtape': CPU,
    'NeedleDrop': CPU,
    'PlasmaGlobe': CPU,
    'PuckStorm': CPU,
    'ThirdEye': CPU,
    'ThousandCranes': CPU,
    'CubeCrush': CPU,
    'Cymatics': CPU,
    'DoubleHelix': CPU,
    'Hive': CPU,
    'InfinityMirror': CPU,
    'Jackpot': CPU,
    'KoiPond': CPU,
    'LavaLamp': CPU,
    'NeonHeart': CPU,
    'PaperCut': CPU,
    'PumpkinChoir': CPU,
    'RobotHead': CPU,
    'SnowGlobe': CPU,
    'SugarSkull': CPU,
    'UfoRave': CPU,
    'Boombox': CPU,
    'BulletTrain': CPU,
    'DiscoFloor': CPU,
    'DreamCatcher': CPU,
    'GhostShip': CPU,
    'MushroomForest': CPU,
    'NeonBilliards': CPU,
    'OniMask': CPU,
    'PendulumWave': CPU,
    'Phoenix': CPU,
    'PipeDream': CPU,
    'SpiralGalaxy': CPU,
    'Supernova': CPU,
    'Tornado': CPU,
    'Volcano': CPU,
    'DominoRun': CPU,
    'DrumKit': CPU,
    'Geode': CPU,
    'HotAirBalloons': CPU,
    'Impossible': CPU,
    'Kraken': CPU,
    'LaserHarp': CPU,
    'NeonSign': CPU,
    'PianoRain': CPU,
    'Popcorn': CPU,
    'ReindeerRun': CPU,
    'RocketLaunch': CPU,
    'SamuraiDuel': CPU,
    'VaultBreaker': CPU,
    'VUMeters': CPU,
    'Carousel': CPU,
    'CometChase': CPU,
    'DeepDive': CPU,
    'FireflyJar': CPU,
    'Gramophone': CPU,
    'Hanami': CPU,
    'Howl': CPU,
    'Lighthouse': CPU,
    'MarbleRun': CPU,
    'NewtonsCradle': CPU,
    'OrbitalDefense': CPU,
    'Peacock': CPU,
    'RobotFactory': CPU,
    'CathedralLight': CPU,
    'WhaleSong': CPU,
    'ArcadeRow': CPU,
    'RockBlaster': CPU,
    'BoogieSkeletons': CPU,
    'Chameleon': CPU,
    'DJOctopus': CPU,
    'FireDancer': CPU,
    'GumballMachine': CPU,
    'IcePalace': CPU,
    'Jukebox': CPU,
    'Koinobori': CPU,
    'PaperPlanes': CPU,
    'PotOfGold': CPU,
    'RubberDucks': CPU,
    'SynthKeys': CPU,
    'Thunderhead': CPU,
    'ClockworkHeart': CPU,
    'DiscoRex': CPU,
    'DragonBoats': CPU,
    'EggHunt': CPU,
    'FlamingoLounge': CPU,
    'HotRod': CPU,
    'MonsterTruck': CPU,
    'MoonBase': CPU,
    'NightOwl': CPU,
    'RollerCoaster': CPU,
    'StairSpring': CPU,
    'SnakeCharmer': CPU,
    'SpiroGears': CPU,
    'SushiTrain': CPU,
    'ToucanTango': CPU,
    'BigDiamond': CPU,
    'BuzzerBeater': CPU,
    'CactusBand': CPU,
    'ClawMachine': CPU,
    'ElephantParade': CPU,
    'GenieLamp': CPU,
    'IronHorse': CPU,
    'KnightMoves': CPU,
    'MadLab': CPU,
    'Monarch': CPU,
    'NeonCat': CPU,
    'PenguinSlide': CPU,
    'SaxSolo': CPU,
    'TikiDrums': CPU,
    'TubeRide': CPU,
    'BeeWaltz': CPU,
    'BinarySuns': CPU,
    'CosmicBowling': CPU,
    'CupidArrow': CPU,
    'GemScope': CPU,
    'HalfPipe': CPU,
    'HauntedHouse': CPU,
    'Longship': CPU,
    'NightTraffic': CPU,
    'Pinwheels': CPU,
    'RamenRave': CPU,
    'RoboBoxing': CPU,
    'SeaTurtle': CPU,
    'TigerEyes': CPU,
    'UmbrellaRain': CPU,
    'BlackHole': CPU,
    'BubbleTea': CPU,
    'BurgerStack': CPU,
    'CuckooClock': CPU,
    'FlyingCarpet': CPU,
    'FrogChoir': CPU,
    'HamsterWheel': CPU,
    'MonkeySwing': CPU,
    'NeonLabyrinth': CPU,
    'DesertWorm': CPU,
    'StarSwarm': CPU,
    'TulipMills': CPU,
    'Turbine': CPU,
    'Typewriter': CPU,
    'WreckingBall': CPU,
    'Anglerfish': CPU,
    'BellTower': CPU,
    'Bonsai': CPU,
    'BrassBlast': CPU,
    'DragonflyPond': CPU,
    'FireworksHarbor': CPU,
    'IceCreamTruck': CPU,
    'MechMarch': CPU,
    'MeteorShield': CPU,
    'Moonwalker': CPU,
    'PinballPlanet': CPU,
    'Popsicles': CPU,
    'Rodeo': CPU,
    'StormChaser': CPU,
    'ZipZap': CPU,
    # effects-particles
    'Fireworks': CPU,
    'ParticleStorm': CPU,
    'Starfield': DEFAULT,
    # effects-psychedelic
    'Kaleidoscope': DEFAULT,
    'Plasma': DEFAULT,
    'Psychedelic': DEFAULT,
    # effects-retro
    'ANSIViewer': CPU,
    'CopperBars': DEFAULT,
    'Dali': (0.35, 0.75),
    'Escher': (0.35, 0.8),
    'FractalZoom': CPU,
    'VanGogh': (0.3, 0.8),
    # effects-rollercoast
    'CoasterCam': CPU,
    'Corkscrew': CPU,
    'FirstDrop': CPU,
    'LogFlume': CPU,
    'MineTrain': CPU,
    'NightCoaster': CPU,
    # effects-tech
    'CyberWar': NO_SPEED,
    'HackerTerminal': DEFAULT,
    'HackerTerminal2': CPU,
    'ReactorBreach': (0.8, 0.5),
    'ThreatMatrix': (0.8, 0.5),
    'TronGrid': DEFAULT,
    # effects-ukiyo-e
    'FloatingWorld': CPU,
    'NightParade': CPU,
    'OndenWatermill': CPU,
    'RaijinDrums': CPU,
    # effects-vector
    'Cube3D': CPU,
    'DiscoBall': DEFAULT,
    'LaserTunnel': (0.9, 0.6),
    'Vector': CPU,
    # projectm-01
    'ProjectMEffect': CPU,
    # media / showcase drop-ins (outside the effect packs)
    'ImageShowcase': CPU,
    'SimShowcase': CPU,
    'TextureShowcase': CPU,
    'UnicornTears': CPU,
    'VideoClips': DEFAULT,       # clip frame index = self.time * fps * speed
    'VideoPlayer': NO_SPEED,
}

#: Several speed forms in one picture; the row above is the dominant term.
MIXED = {
    'AudioSpectrogram': 'beat sweep and sparkle use plain iTime',
    'AudioTracks': 'backdrop, sweep and playhead laser use other forms',
    'AudioWaveforms': 'CPU wave ripples use self.time * speed',
    'DiscoBall': 'camera kick uses plain iTime',
}

#: Effects whose owning drop-in has not declared its constants yet (name ->
#: drop-in).  Strict xfail: once the drop-in declares them these XPASS and
#: the entry must be removed.  Empty since 2026-12-05.
PENDING: dict[str, str] = {}

SPEED_PAIRS = [(1.0, 1.3), (1.0, 0.5), (2.5, 1.0), (0.3, 4.0), (0.05, 10.0)]

_BY_NAME = {cls.__name__: cls for cls in get_effects()}


def _declared(cls) -> tuple[float, float]:
    return (float(getattr(cls, 'SPEED_TIME_BIAS', 0.0)),
            float(getattr(cls, 'SPEED_TIME_SCALE', 1.0)))


def _maybe_pending(name: str):
    if name in PENDING:
        return pytest.param(name, marks=pytest.mark.xfail(
            strict=True, reason=f'{PENDING[name]} must declare SPEED_TIME_BIAS/SCALE 1/0'))
    return name


_WITH_SPEED = sorted(n for n, form in PHASE.items() if form is not None)


def test_every_effect_is_classified() -> None:
    unclassified = sorted(set(_BY_NAME) - set(PHASE))
    assert not unclassified, (
        'Effects with no speed-phase decision (read the shader and update code, '
        f'declare SPEED_TIME_BIAS/SCALE if needed, add a PHASE row): {unclassified}')


def test_no_stale_rows() -> None:
    assert not sorted(set(PHASE) - set(_BY_NAME))
    assert set(MIXED) <= set(PHASE) and set(PENDING) <= set(PHASE)


@pytest.mark.parametrize('name', sorted(n for n, f in PHASE.items() if f is None))
def test_no_speed_effects_have_no_speed_parameter(name) -> None:
    import inspect
    src = inspect.getsource(_BY_NAME[name])
    assert "'speed'" not in src and '"speed"' not in src
    assert not hasattr(_BY_NAME[name], 'SPEED_TIME_BIAS')


@pytest.mark.parametrize('name', [_maybe_pending(n) for n in _WITH_SPEED])
def test_declared_constants_match_the_classification(name) -> None:
    assert _declared(_BY_NAME[name]) == pytest.approx(PHASE[name])


@pytest.mark.parametrize(('old', 'new'), SPEED_PAIRS)
@pytest.mark.parametrize('name', [_maybe_pending(n) for n in _WITH_SPEED])
def test_apply_speed_keeps_the_real_phase_continuous(name, old, new) -> None:
    """The effect's real phase, ``time * (bias + scale * speed)``, does not move."""
    bias, scale = PHASE[name]
    fx = object.__new__(_BY_NAME[name])          # class constants, no GL needed
    fx.parameters = {'speed': old}
    fx.time = 6100.0
    before = fx.time * (bias + scale * old)
    assert apply_speed(fx, new) == new
    assert fx.time * (bias + scale * new) == pytest.approx(before, rel=1e-9)


@pytest.mark.parametrize('name', [_maybe_pending(n) for n in sorted(PHASE) if PHASE[n] == CPU])
def test_cpu_integrated_effects_keep_their_clock(name) -> None:
    fx = object.__new__(_BY_NAME[name])
    fx.parameters = {'speed': 1.0}
    fx.time = 6100.0
    apply_speed(fx, 1.3)
    assert fx.time == 6100.0


# ------------------------------------------------ rendered check (headless GL)

#: Effects that jumped before this fix (audit P2-1 tables), one per mechanism.
RENDER_SAMPLE = ['SpaceDance', 'CloudBounce', 'SunShip3000', 'ReactorBreach',
                 'NebulaDrift', 'WarpDrive', 'LogFlume', 'RaijinDrums']
W, H = 320, 180
#: The step across a 1.0 -> 1.3 speed change, relative to a constant-speed
#: frame step.  Continuous motion at 1.3x speed measures ~1-2x; before the
#: fix these effects measured 5-50x.
MAX_RATIO = 3.0


@pytest.fixture(scope='module')
def gl():
    moderngl = pytest.importorskip('moderngl')
    try:
        ctx = moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f'no headless EGL context: {exc}')
    fbo = ctx.framebuffer([ctx.texture((W, H), 4)], ctx.depth_renderbuffer((W, H)))
    yield ctx, fbo
    fbo.release()
    ctx.release()


def _speed_step_ratio(gl, cls, monkeypatch) -> float:
    ctx, fbo = gl
    monkeypatch.setattr(np.random, 'SeedSequence',
                        lambda *a, **k: types.SimpleNamespace(entropy=1234))
    fx = cls(ctx, W, H, {})
    monkeypatch.undo()
    audio, dt = AudioData(), 1.0 / 60.0

    def frame():
        fx.update(dt, audio)
        fbo.use()
        ctx.viewport = (0, 0, W, H)
        fbo.clear(0.0, 0.0, 0.0, 1.0)
        fx.render()
        return np.frombuffer(fbo.read(components=3), dtype=np.uint8).astype(np.int16)

    try:
        apply_speed(fx, 1.0, continuous=False)
        prev = None
        for _ in range(20):
            prev = frame()
        steps = []
        for _ in range(4):
            cur = frame()
            steps.append(float(np.abs(cur - prev).mean()))
            prev = cur
        apply_speed(fx, 1.3)
        jump = float(np.abs(frame() - prev).mean())
        return jump / max(float(np.mean(steps)), 1e-3)
    finally:
        fx.destroy()


@pytest.mark.parametrize('name', RENDER_SAMPLE)
def test_rendered_frame_does_not_jump_on_a_speed_change(gl, name, monkeypatch) -> None:
    ratio = _speed_step_ratio(gl, _BY_NAME[name], monkeypatch)
    assert ratio < MAX_RATIO, f'{name}: step across the speed change is {ratio:.1f}x normal'
