"""The review pack (drop-ins/effects-new): every effect draws, moves and cleans up.

Rendering tests are offscreen EGL and skip where none is available.  The
simulations and the New Year clock are checked without a GL context.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pytest

from unicornviz.dropins import load_dropin_symbol
from unicornviz.effects.base import AudioData

moderngl = pytest.importorskip('moderngl')
W, H = 256, 144

#: review category -> file -> (class, target category it moves to once approved)
BATCHES: dict[str, dict[str, tuple[str, str]]] = {'new': {
    'crystal_breaker': ('CrystalBreaker', 'vector'),
    'gas_giant': ('GasGiant', 'cosmic'),
    'gearworks': ('Gearworks', 'tech'),
    'harmonograph': ('Harmonograph', 'vector'),
    'iris_gate': ('IrisGate', 'immersive'),
    'jellyfish_ballroom': ('JellyfishBallroom', 'immersive'),
    'lantern_river': ('LanternRiver', 'immersive'),
    'main_stage': ('MainStage', 'feature'),
    'mandala_bloom': ('MandalaBloom', 'psychedelic'),
    'midnight_drop': ('MidnightDrop', 'holiday'),
    'midway': ('Midway', 'feature'),
    'mixtape': ('Mixtape', 'retro'),
    'moon_dragon': ('MoonDragon', 'ukiyo-e'),
    'motherboard': ('Motherboard', 'tech'),
    'needle_drop': ('NeedleDrop', 'feature'),
    'op_art': ('OpArt', 'psychedelic'),
    'plasma_globe': ('PlasmaGlobe', 'tech'),
    'puck_storm': ('PuckStorm', 'games'),
    'pulsar': ('Pulsar', 'cosmic'),
    'ribbon_dancers': ('RibbonDancers', 'particles'),
    'serpent_arena': ('SerpentArena', 'games'),
    'skyscraper_run': ('SkyscraperRun', 'flying'),
    'sunset_strip': ('SunsetStrip', 'retro'),
    'tesseract': ('Tesseract', 'vector'),
    'third_eye': ('ThirdEye', 'psychedelic'),
    'thousand_cranes': ('ThousandCranes', 'ukiyo-e'),
    'totality': ('Totality', 'cosmic'),
    'twister': ('Twister', 'retro'),
    'voltage_pinball': ('VoltagePinball', 'games'),
    'wall_of_sound': ('WallOfSound', 'feature'),
}, 'new 2': {
    'cube_crush': ('CubeCrush', 'vector'),
    'cymatics': ('Cymatics', 'psychedelic'),
    'double_helix': ('DoubleHelix', 'tech'),
    'hive': ('Hive', 'tech'),
    'infinity_mirror': ('InfinityMirror', 'immersive'),
    'jackpot': ('Jackpot', 'games'),
    'koi_pond': ('KoiPond', 'ukiyo-e'),
    'lava_lamp': ('LavaLamp', 'retro'),
    'neon_heart': ('NeonHeart', 'feature'),
    'paper_cut': ('PaperCut', 'vector'),
    'pumpkin_choir': ('PumpkinChoir', 'holiday'),
    'robot_head': ('RobotHead', 'feature'),
    'snow_globe': ('SnowGlobe', 'holiday'),
    'sugar_skull': ('SugarSkull', 'psychedelic'),
    'ufo_rave': ('UfoRave', 'cosmic'),
    'boombox': ('Boombox', 'retro'),
    'bullet_train': ('BulletTrain', 'flying'),
    'disco_floor': ('DiscoFloor', 'retro'),
    'dream_catcher': ('DreamCatcher', 'vector'),
    'ghost_ship': ('GhostShip', 'holiday'),
    'mushroom_forest': ('MushroomForest', 'psychedelic'),
    'neon_billiards': ('NeonBilliards', 'games'),
    'oni_mask': ('OniMask', 'ukiyo-e'),
    'pendulum_wave': ('PendulumWave', 'particles'),
    'phoenix': ('Phoenix', 'feature'),
    'pipe_dream': ('PipeDream', 'psychedelic'),
    'spiral_galaxy': ('SpiralGalaxy', 'cosmic'),
    'supernova': ('Supernova', 'cosmic'),
    'tornado': ('Tornado', 'immersive'),
    'volcano': ('Volcano', 'immersive'),
}, 'new 3': {
    'domino_run': ('DominoRun', 'games'),
    'drum_kit': ('DrumKit', 'feature'),
    'geode': ('Geode', 'psychedelic'),
    'hot_air_balloons': ('HotAirBalloons', 'flying'),
    'impossible': ('Impossible', 'vector'),
    'kraken': ('Kraken', 'immersive'),
    'laser_harp': ('LaserHarp', 'feature'),
    'neon_sign': ('NeonSign', 'retro'),
    'piano_rain': ('PianoRain', 'feature'),
    'popcorn': ('Popcorn', 'particles'),
    'reindeer_run': ('ReindeerRun', 'holiday'),
    'rocket_launch': ('RocketLaunch', 'cosmic'),
    'samurai_duel': ('SamuraiDuel', 'ukiyo-e'),
    'vault_breaker': ('VaultBreaker', 'tech'),
    'vu_meters': ('VUMeters', 'retro'),
    'carousel': ('Carousel', 'feature'),
    'comet_chase': ('CometChase', 'cosmic'),
    'deep_dive': ('DeepDive', 'tech'),
    'firefly_jar': ('FireflyJar', 'chill'),
    'gramophone': ('Gramophone', 'feature'),
    'hanami': ('Hanami', 'ukiyo-e'),
    'howl': ('Howl', 'immersive'),
    'lighthouse': ('Lighthouse', 'immersive'),
    'marble_run': ('MarbleRun', 'games'),
    'newtons_cradle': ('NewtonsCradle', 'vector'),
    'orbital_defense': ('OrbitalDefense', 'games'),
    'peacock': ('Peacock', 'feature'),
    'robot_factory': ('RobotFactory', 'tech'),
    'stained_glass': ('CathedralLight', 'immersive'),
    'whale_song': ('WhaleSong', 'chill'),
}, 'new 4': {
    'arcade_row': ('ArcadeRow', 'retro'),
    'rock_blaster': ('RockBlaster', 'flying'),
    'boogie_skeletons': ('BoogieSkeletons', 'holiday'),
    'chameleon': ('Chameleon', 'psychedelic'),
    'dj_octopus': ('DJOctopus', 'feature'),
    'fire_dancer': ('FireDancer', 'particles'),
    'gumball': ('GumballMachine', 'physics'),
    'ice_palace': ('IcePalace', 'immersive'),
    'jukebox': ('Jukebox', 'retro'),
    'koinobori': ('Koinobori', 'ukiyo-e'),
    'paper_planes': ('PaperPlanes', 'flying'),
    'pot_of_gold': ('PotOfGold', 'holiday'),
    'rubber_ducks': ('RubberDucks', 'feature'),
    'synth_keys': ('SynthKeys', 'feature'),
    'thunderhead': ('Thunderhead', 'immersive'),
    'clockwork_heart': ('ClockworkHeart', 'tech'),
    'disco_rex': ('DiscoRex', 'party'),
    'dragon_boat': ('DragonBoats', 'nautical'),
    'egg_hunt': ('EggHunt', 'holiday'),
    'flamingos': ('FlamingoLounge', 'chill'),
    'hot_rod': ('HotRod', 'retro'),
    'monster_truck': ('MonsterTruck', 'arena'),
    'moon_base': ('MoonBase', 'cosmic'),
    'night_owl': ('NightOwl', 'feature'),
    'roller_coaster': ('RollerCoaster', 'ride'),
    'stair_spring': ('StairSpring', 'physics'),
    'snake_charmer': ('SnakeCharmer', 'animals'),
    'spiro_gears': ('SpiroGears', 'geometric'),
    'sushi_train': ('SushiTrain', 'ukiyo-e'),
    'toucan': ('ToucanTango', 'animals'),
}, 'new 5': {
    'big_diamond': ('BigDiamond', 'geometric'),
    'buzzer_beater': ('BuzzerBeater', 'sports'),
    'cactus_band': ('CactusBand', 'music'),
    'claw_machine': ('ClawMachine', 'game'),
    'elephant_parade': ('ElephantParade', 'animals'),
    'genie_lamp': ('GenieLamp', 'magic'),
    'iron_horse': ('IronHorse', 'ride'),
    'knight_moves': ('KnightMoves', 'game'),
    'mad_lab': ('MadLab', 'science'),
    'monarch': ('Monarch', 'animals'),
    'neon_cat': ('NeonCat', 'cyberpunk'),
    'penguin_slide': ('PenguinSlide', 'animals'),
    'sax_solo': ('SaxSolo', 'music'),
    'tiki_drums': ('TikiDrums', 'tropical'),
    'tube_ride': ('TubeRide', 'speed'),
    'bee_waltz': ('BeeWaltz', 'animals'),
    'binary_suns': ('BinarySuns', 'cosmic'),
    'cosmic_bowling': ('CosmicBowling', 'sports'),
    'cupid_arrow': ('CupidArrow', 'love'),
    'gem_scope': ('GemScope', 'geometric'),
    'half_pipe': ('HalfPipe', 'sports'),
    'haunted_house': ('HauntedHouse', 'holiday'),
    'longship': ('Longship', 'nautical'),
    'night_traffic': ('NightTraffic', 'city'),
    'pinwheels': ('Pinwheels', 'toys'),
    'ramen_rave': ('RamenRave', 'food'),
    'robo_boxing': ('RoboBoxing', 'sports'),
    'sea_turtle': ('SeaTurtle', 'animals'),
    'tiger_eyes': ('TigerEyes', 'animals'),
    'umbrella_rain': ('UmbrellaRain', 'rain'),
}, 'new 6': {
    'black_hole': ('BlackHole', 'cosmic'),
    'bubble_tea': ('BubbleTea', 'food'),
    'burger_stack': ('BurgerStack', 'food'),
    'cuckoo_clock': ('CuckooClock', 'clock'),
    'flying_carpet': ('FlyingCarpet', 'magic'),
    'frog_choir': ('FrogChoir', 'animals'),
    'hamster_wheel': ('HamsterWheel', 'animals'),
    'monkey_swing': ('MonkeySwing', 'animals'),
    'neon_labyrinth': ('NeonLabyrinth', 'geometric'),
    'sand_worm': ('DesertWorm', 'monster'),
    'star_swarm': ('StarSwarm', 'arcade'),
    'tulip_mills': ('TulipMills', 'landscape'),
    'turbine': ('Turbine', 'geometric'),
    'typewriter': ('Typewriter', 'retro'),
    'wrecking_ball': ('WreckingBall', 'construction'),
    'anglerfish': ('Anglerfish', 'ocean'),
    'bell_tower': ('BellTower', 'music'),
    'bonsai': ('Bonsai', 'nature'),
    'brass_blast': ('BrassBlast', 'music'),
    'dragonfly_pond': ('DragonflyPond', 'nature'),
    'fireworks_harbor': ('FireworksHarbor', 'celebration'),
    'ice_cream_truck': ('IceCreamTruck', 'food'),
    'mech_march': ('MechMarch', 'robots'),
    'meteor_shield': ('MeteorShield', 'cosmic'),
    'moonwalker': ('Moonwalker', 'cosmic'),
    'pinball': ('PinballPlanet', 'arcade'),
    'popsicles': ('Popsicles', 'food'),
    'rodeo': ('Rodeo', 'animals'),
    'storm_chaser': ('StormChaser', 'weather'),
    'zip_zap': ('ZipZap', 'geometric'),
}}
EFFECTS = {f: v for batch in BATCHES.values() for f, v in batch.items()}


def _cls(name: str, symbol: str | None = None) -> Any:
    try:
        return load_dropin_symbol(f'effects-new/{name}.py', symbol or EFFECTS[name][0])
    except Exception as exc:
        pytest.skip(f'effects-new unavailable: {exc}')


@pytest.fixture(scope='module')
def gl() -> Any:
    try:
        ctx = moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f'no headless EGL context: {exc}')
    # Stands in for the screen: like the app's, it outlives every effect.
    ctx.extra = ctx.framebuffer([ctx.texture((8, 8), 4)])
    ctx.extra.use()
    yield ctx
    ctx.release()


def _audio(frame: int) -> AudioData:
    """A steady four-to-the-floor at 30 fps, two beats a second."""
    a = AudioData()
    fall = math.exp(-(frame % 15) / 4.0)
    a.beat = 1.0 if frame % 15 == 0 else 0.0
    a.bass = a.bass_n = 0.2 + 0.8 * fall
    a.mid = a.mid_n = 0.5
    a.treble = a.treble_n = 0.8 * math.exp(-((frame + 7) % 15) / 3.0)
    a.bands[:] = np.linspace(1.0, 0.1, 64) * a.bass
    return a


def _run(gl: Any, effect: Any, frames: int, shots: tuple[int, ...] = ()) -> list[np.ndarray]:
    target = gl.framebuffer([gl.texture((effect.width, effect.height), 4)])
    out = []
    for n in range(frames):
        effect.update(1 / 30, _audio(n))
        target.use()
        gl.viewport = (0, 0, effect.width, effect.height)
        gl.clear(0.0, 0.0, 0.0, 1.0)
        effect.render()
        assert gl.fbo is target, 'render() must leave the caller target bound'
        if n in shots:
            px = np.frombuffer(target.read(components=3, alignment=1), np.uint8)
            out.append(px.reshape(effect.height, effect.width, 3).astype(int))
    gl.extra.use()                       # never release a bound target
    texture = target.color_attachments[0]
    target.release()
    texture.release()
    return out


@pytest.mark.parametrize('name', EFFECTS)
def test_draws_moves_and_leaves_no_gl_error(gl: Any, name: str) -> None:
    effect = _cls(name)(gl, W, H, {})
    try:
        early, late = _run(gl, effect, 76, (20, 75))
    finally:
        effect.destroy()
    assert gl.error == 'GL_NO_ERROR'
    assert early.max() > 90 and early.std() > 4          # a picture, not a blank
    assert np.abs(early - late).mean() > 1.0             # and it moves


@pytest.mark.parametrize('name', EFFECTS)
def test_two_runs_do_not_look_alike(gl: Any, name: str) -> None:
    first = []
    for _ in range(2):
        effect = _cls(name)(gl, W, H, {})
        first += _run(gl, effect, 2, (1,))
        effect.destroy()
    assert np.abs(first[0] - first[1]).mean() > 0.4


@pytest.mark.parametrize('name', EFFECTS)
def test_survives_silence_a_stall_and_a_resize(gl: Any, name: str) -> None:
    effect = _cls(name)(gl, W, H, {})
    try:
        effect.update(2.0, AudioData())                  # a two-second stall
        effect.resize(160, 200)
        shot = _run(gl, effect, 3, (2,))[0]
        assert shot.shape[:2] == (200, 160)
        assert shot.max() > 20
    finally:
        effect.destroy()
    assert gl.error == 'GL_NO_ERROR'


@pytest.mark.parametrize('name', EFFECTS)
def test_tags_carry_the_review_and_the_target_category(name: str) -> None:
    batch = next(b for b, files in BATCHES.items() if name in files)
    assert _cls(name).TAGS[:2] == [batch, EFFECTS[name][1]]


# -- Op Art --------------------------------------------------------------------

def test_op_art_stays_under_the_flash_ceiling(gl: Any) -> None:
    """No spot goes light-dark-light more than 3 times a second, even flat out."""
    effect = _cls('op_art')(gl, 64, 36, {'speed': 5.0, 'bulge': 0.0})
    for which in range(5):
        effect._from = effect._to = which
        effect._beats = 1                                # no wipe in this run
        frames = np.array([f.mean(axis=2) for f in _run(gl, effect, 120, tuple(range(120)))])
        light = np.where(frames > 150, 1, np.where(frames < 90, -1, 0))
        flips = np.zeros(light.shape[1:])
        state = light[0].copy()
        for now in light[1:]:
            turned = (now != 0) & (now != state)
            flips += turned
            state = np.where(now != 0, now, state)
        # Two flips are one flash; four seconds; the calmest three quarters of
        # the frame is what the 25%-of-the-area rule is about.
        assert np.percentile(flips, 75) / 2 / 4 <= 3.0, which
    effect.destroy()


# -- Gearworks -----------------------------------------------------------------

def test_every_gear_really_meshes_with_its_driver(gl: Any) -> None:
    """At each contact a tooth of one gear faces a gap of the other."""
    cls = _cls('gearworks')
    train = _cls('gearworks', '_TRAIN')
    effect = cls(gl, W, H, {})
    try:
        for angle in (0.0, 0.37, 4.2):
            turn = angle * effect._ratio + effect._phase
            for i, (teeth, parent, bearing) in enumerate(train):
                if parent < 0:
                    continue
                b = math.radians(bearing)
                ours = ((b + math.pi - turn[i]) / (2 * math.pi) * teeth) % 1.0
                theirs = ((b - turn[parent]) / (2 * math.pi) * train[parent][0]) % 1.0
                assert (ours + theirs) % 1.0 == pytest.approx(0.5, abs=1e-6)
        reach = effect._radius[:, None] + effect._radius[None]
        apart = np.linalg.norm(effect._pos[:, None] - effect._pos[None], axis=2)
        joined = {(i, p) for i, (_, p, _) in enumerate(train)}
        for i in range(len(train)):
            for j in range(i):
                if (i, j) not in joined:
                    assert apart[i, j] > reach[i, j] + effect._MODULE * 2
    finally:
        effect.destroy()


# -- Voltage -------------------------------------------------------------------

def test_pinball_keeps_playing(gl: Any) -> None:
    """Two minutes of play: balls stay on the table, score climbs, none stick."""
    effect = _cls('voltage_pinball')(gl, W, H, {})
    start, last, idle = effect._score, effect._score, 0
    try:
        for n in range(30 * 120):
            effect.update(1 / 30, _audio(n))
            for on, (x, y, vx, vy) in zip(effect._on, effect._ball, strict=True):
                assert all(map(math.isfinite, (x, y, vx, vy)))
                if on:
                    assert abs(x) < 1.66 and -1.1 < y < 0.96, 'ball went through a wall'
            idle = 0 if effect._score != last else idle + 1
            last = effect._score
            assert idle < 30 * 15, 'nothing scored for fifteen seconds'
    finally:
        effect.destroy()
    assert last > start + 2000


# -- Serpent Arena -------------------------------------------------------------

def test_serpent_grid_always_matches_the_bodies(gl: Any) -> None:
    effect = _cls('serpent_arena')(gl, W, H, {})
    crashes = 0
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            crashes += any(not s.cells for s in effect._players)
            if n % 10 == 0:
                want = np.zeros_like(effect._taken)
                for s in effect._players:
                    for cell in s.cells:
                        want[cell] += 1
                np.testing.assert_array_equal(effect._taken, want)
                assert want.max() <= 1, 'two serpents in one cell'
                assert not any(want[c] for c in effect._food)
        assert max(len(s.cells) for s in effect._players) > 8
    finally:
        effect.destroy()


# -- Moon Dragon ---------------------------------------------------------------

def test_the_dragon_stays_in_one_piece_and_on_screen(gl: Any) -> None:
    effect = _cls('moon_dragon')(gl, W, H, {})
    seen = 0
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            links = np.linalg.norm(np.diff(effect._spine, axis=0), axis=1)
            assert links.max() < effect._GAP * 1.001
            x, y = effect._head
            seen += abs(x) < 1.7 and abs(y) < 0.95
    finally:
        effect.destroy()
    assert seen > 30 * 60 * 0.9


# -- Midnight Drop -------------------------------------------------------------

def test_the_calendar_drives_the_new_year() -> None:
    moment, year = (_cls('midnight_drop', n) for n in ('year_moment', 'shown_year'))
    assert moment(datetime(2026, 12, 31, 22, 59, 59)) == ('loop', 0.0)
    assert moment(datetime(2026, 12, 31, 23, 0, 0)) == ('count', 3600.0)
    assert moment(datetime(2026, 12, 31, 23, 59, 50)) == ('count', 10.0)
    assert moment(datetime(2027, 1, 1, 0, 0, 0)) == ('party', 0.0)
    assert moment(datetime(2027, 1, 1, 1, 0, 0)) == ('loop', 0.0)
    assert year(datetime(2026, 12, 31, 23, 59, 59)) == 2027
    assert year(datetime(2027, 1, 1)) == 2027


def test_the_ball_lands_at_midnight(gl: Any) -> None:
    effect = _cls('midnight_drop')(gl, W, H, {})
    now = datetime(2026, 12, 31, 23, 58, 55)
    effect._now = lambda: now
    seen = {}
    try:
        for n in range(30 * 70):
            now += timedelta(seconds=1 / 30)
            effect.update(1 / 30, _audio(n))
            seen[now.replace(microsecond=0)] = (effect._text(), effect._ball, effect._party)
    finally:
        effect.destroy()
    text, ball, party = seen[datetime(2026, 12, 31, 23, 58, 58)]
    assert text == ('0102', True) and ball > 0.97 and party < 0.05
    text, ball, _ = seen[datetime(2026, 12, 31, 23, 59, 30)]
    assert text[1] and text[0] in ('0029', '0030') and 0.4 < ball < 0.6
    text, ball, party = seen[datetime(2027, 1, 1, 0, 0, 3)]
    assert text == ('2027', False) and ball < 0.02 and party > 0.95


# -- Crystal Breaker -----------------------------------------------------------

def test_crystal_answers_every_kick(gl: Any) -> None:
    """An ordinary beat knocks shards out, flips faces, and it settles again."""
    effect = _cls('crystal_breaker')(gl, W, H, {})
    try:
        quiet, kick = AudioData(), _audio(0)
        quiet.treble = quiet.treble_n = 0.0              # hats flip faces too
        effect.update(1 / 30, quiet)
        tint = effect._tint.copy()
        effect.update(1 / 30, kick)                      # beat 1: not a big one
        flipped = int((effect._tint != tint).sum())
        assert 15 <= flipped <= 65
        reach = 0.0
        for _ in range(8):
            effect.update(1 / 30, quiet)
            reach = max(reach, float(effect._jab.max()))
        assert reach > 0.45
        for _ in range(90):
            effect.update(1 / 30, quiet)
        assert effect._jab.max() < 0.02 and effect._spark.max() < 0.02
    finally:
        effect.destroy()


# -- Puck Storm ----------------------------------------------------------------

def test_puck_storm_keeps_playing(gl: Any) -> None:
    """Three minutes of play: pucks stay on the table, both sides score."""
    effect = _cls('puck_storm')(gl, W, H, {})
    before, goals, still = list(effect._score), [0, 0], [0, 0, 0]
    try:
        for n in range(30 * 180):
            effect.update(1 / 30, _audio(n))
            for i, (x, y, vx, vy) in enumerate(effect._puck):
                assert all(map(math.isfinite, (x, y, vx, vy)))
                assert abs(x) < 1.85 and abs(y) <= 0.85
                assert math.hypot(vx, vy) < 3.5
                still[i] = 0 if math.hypot(vx, vy) > 0.05 else still[i] + 1
                assert still[i] < 60, 'a puck is stuck'
            for side, (x, y, *_rest) in enumerate(effect._mallet):
                assert abs(y) < 0.85 and (x < 0) == (side == 0)
            for side in (0, 1):
                goals[side] += max(0, effect._score[side] - before[side])
            before = list(effect._score)
            assert max(before) <= 9
    finally:
        effect.destroy()
    assert min(goals) >= 3, goals


# -- Harmonograph --------------------------------------------------------------

def test_harmonograph_never_repeats_a_ratio_or_runs_dry(gl: Any) -> None:
    effect = _cls('harmonograph')(gl, W, H, {})
    try:
        last, seen = effect._last, 0
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert 1 <= len(effect._figures) <= 2
            if effect._figures[-1]['age'] < 0.01:
                assert effect._last != last
                last, seen = effect._last, seen + 1
        assert seen >= 4
    finally:
        effect.destroy()


# -- Cube Crush ----------------------------------------------------------------

def test_cube_crush_keeps_every_sticker_and_comes_back_solved(gl: Any) -> None:
    effect = _cls('cube_crush')(gl, W, H, {})
    try:
        solved = 0
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert (np.bincount(effect._face, minlength=6) == 9).all()
            if effect._win > 0.9:
                faces = effect._face.reshape(6, 9)
                assert (faces == faces[:, :1]).all(), 'cheered with an unsolved cube'
                solved += 1
        assert solved
    finally:
        effect.destroy()


# -- Koi Pond ------------------------------------------------------------------

@pytest.mark.parametrize('seed', range(6))
def test_koi_never_leave_the_pond(gl: Any, seed: int) -> None:
    cls = _cls('koi_pond')
    effect = cls(gl, W, H, {})
    try:
        effect.rng = np.random.default_rng(seed)
        for k in effect._koi:
            k[:3] = [float(v) for v in effect.rng.uniform((-1.4, -0.7, 0.0), (1.4, 0.7, 6.28))]
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert all(abs(k[0]) < 1.9 and abs(k[1]) < 1.15 for k in effect._koi), n
    finally:
        effect.destroy()


# -- Jackpot -------------------------------------------------------------------

def test_jackpot_pays_only_for_three_alike_and_keeps_playing(gl: Any) -> None:
    effect = _cls('jackpot')(gl, W, H, {})
    try:
        effect.rng = np.random.default_rng(7)
        wins = rounds = stage = 0
        for n in range(30 * 120):
            effect.update(1 / 30, _audio(n))
            if effect._stage == 6 and stage != 6:
                rounds += 1
                alike = len({effect._shown(k) for k in range(3)}) == 1
                assert (effect._win == 1.0) == alike
                wins += alike
            stage = effect._stage
        assert rounds > 15 and 0 < wins < rounds
    finally:
        effect.destroy()


# -- Neon Billiards ------------------------------------------------------------

@pytest.mark.parametrize('seed', range(4))
def test_billiards_clears_the_table_and_racks_again(gl: Any, seed: int) -> None:
    """Balls stay on the cloth, never overlap for long, and the game never stalls."""
    effect = _cls('neon_billiards')(gl, W, H, {})
    try:
        effect.rng = np.random.default_rng(seed)
        racks, before = 0, 9
        for n in range(30 * 300):
            effect.update(1 / 30, _audio(n))
            on = [b for b in effect._balls if b[4] >= 1.0]
            assert all(abs(b[0]) <= 1.60 and abs(b[1]) <= 0.82 for b in on)
            assert all(math.hypot(b[2], b[3]) <= 6.6 for b in on)
            left = sum(b[4] >= 1.0 for b in effect._balls[1:])
            if left == 9 and before < 5:
                racks += 1
            before = left
        assert effect._sunk >= 9 and racks >= 1, (effect._sunk, effect._shots)
    finally:
        effect.destroy()


def test_billiards_waits_for_the_last_ball_to_drop(gl: Any) -> None:
    # A beat while it was still dropping aimed at an empty table and crashed.
    effect = _cls('neon_billiards')(gl, W, H, {})
    try:
        for ball in effect._balls[1:]:
            ball[4] = 0.0
        effect._balls[-1][:5] = [1.5, 0.7, 0.0, 0.0, 0.99]
        for _ in range(12):
            effect.update(1 / 60, _audio(0))
        assert sum(ball[4] >= 1.0 for ball in effect._balls[1:]) == 9
    finally:
        effect.destroy()


# -- Pendulum Wave -------------------------------------------------------------

def test_pendulums_fall_back_into_line_every_cycle(gl: Any) -> None:
    effect = _cls('pendulum_wave')(gl, W, H, {})
    try:
        for phase, together in ((0.0, True), (24.0, False), (47.9999, True), (7.3, False)):
            effect._phase = phase
            now = effect._angles()[::4]
            assert (max(now) - min(now) < 0.01) == together, phase
    finally:
        effect.destroy()


# -- Supernova -----------------------------------------------------------------

def test_supernova_builds_up_and_explodes_on_schedule(gl: Any) -> None:
    effect = _cls('supernova')(gl, W, H, {})
    try:
        effect._count, bangs, last, biggest = 0, [], 9.0, 0.0
        for n in range(30 * 40):
            effect.update(1 / 30, _audio(n))
            if effect._age < last:
                bangs.append(n)
                assert biggest > 0.3, 'it never swelled'
                assert effect._star < 0.12, 'it blew up without collapsing'
                biggest = 0.0
            last, biggest = effect._age, max(biggest, effect._star)
        assert len(bangs) == 4
        assert {b - a for a, b in zip(bangs, bangs[1:])} == {20 * 15}     # twenty beats
    finally:
        effect.destroy()


# -- Vault Breaker -------------------------------------------------------------

def test_vault_opens_only_with_every_notch_lined_up(gl: Any) -> None:
    effect = _cls('vault_breaker')(gl, W, H, {})
    try:
        opened, was = 0, True
        for n in range(30 * 40):
            effect.update(1 / 30, _audio(n))
            now = effect._open > 0.5
            if now and not was:
                opened += 1
                for ring in effect._ring:                # every notch points straight up
                    off = (ring - math.pi / 2 + math.pi) % (2 * math.pi) - math.pi
                    assert abs(off) < 0.05
            was = now
        assert opened in (4, 5)                          # once every sixteen beats
    finally:
        effect.destroy()


def test_vault_never_starts_partway_through_locking(gl: Any) -> None:
    # Starting on beat 11 skipped the first ring, so the door opened out of line.
    for _ in range(60):
        effect = _cls('vault_breaker')(gl, W, H, {})
        try:
            assert effect._count < 11
        finally:
            effect.destroy()


# -- Popcorn -------------------------------------------------------------------

def test_popcorn_stays_in_the_case_and_never_jams(gl: Any) -> None:
    effect = _cls('popcorn')(gl, W, H, {})
    try:
        effect.rng = np.random.default_rng(3)
        effect._fill, scoops, was = 0.9, 0, False
        for n in range(30 * 120):
            effect.update(1 / 30, _audio(n))
            assert 0.0 <= effect._fill <= 1.0
            assert all(abs(c[0]) <= 0.961 and -0.8 < c[1] <= 0.51 for c in effect._corn if c[5])
            scoops += effect._scoop and not was
            was = effect._scoop
        assert scoops >= 2
    finally:
        effect.destroy()


# -- Rocket Launch -------------------------------------------------------------

def test_rocket_reaches_orbit_and_returns_to_the_pad(gl: Any) -> None:
    effect = _cls('rocket_launch')(gl, W, H, {})
    try:
        flights, high = 0, 0.0
        for n in range(30 * 120):
            effect.update(1 / 30, _audio(n))
            if effect._alt < high - 0.5:
                assert high > 0.9 and effect._stage <= 1
                flights, high = flights + 1, 0.0
            high = max(high, effect._alt)
        assert flights >= 2
    finally:
        effect.destroy()


# -- Orbital Defense -----------------------------------------------------------

def test_orbital_defense_holds_the_line_and_never_runs_dry(gl: Any) -> None:
    effect = _cls('orbital_defense')(gl, W, H, {})
    try:
        for n in range(30 * 120):
            effect.update(1 / 30, _audio(n))
            assert 1.0 <= effect._shield <= 6.0
            assert all(math.isfinite(v) for rock in effect._rocks for v in rock)
        assert effect._kills >= 60
        assert any(rock[4] > 0.0 for rock in effect._rocks)
    finally:
        effect.destroy()


# -- Newton's Cradle -----------------------------------------------------------

def test_cradle_keeps_swinging_and_swaps_ends(gl: Any) -> None:
    effect = _cls('newtons_cradle')(gl, W, H, {})
    try:
        clicks, side = effect._clicks, effect._side
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert 0.0 <= effect._swing < 1.5
            if effect._clicks == clicks + 1:
                assert effect._side == -side
            clicks, side = effect._clicks, effect._side
        assert clicks >= 40
    finally:
        effect.destroy()


# -- Marble Run ----------------------------------------------------------------

@pytest.mark.parametrize('seed', [1, 2, 3])
def test_marbles_keep_pouring_and_never_get_stuck(gl: Any, seed: int) -> None:
    effect = _cls('marble_run')(gl, W, H, {})
    try:
        effect.rng = np.random.default_rng(seed)
        fell, was = np.zeros(26), effect._pos.copy()
        for n in range(30 * 90):
            effect.update(1 / 30, _audio(n))
            assert np.isfinite(effect._pos).all() and np.isfinite(effect._vel).all()
            fell += effect._pos[:, 1] - was[:, 1] > 0.8        # back up to the spout
            was = effect._pos.copy()
        assert (fell >= 2).all()
    finally:
        effect.destroy()


# -- Robot Factory -------------------------------------------------------------

def test_robot_line_steps_on_every_other_beat(gl: Any) -> None:
    effect = _cls('robot_factory')(gl, W, H, {})
    try:
        start = effect._count
        for n in range(30 * 20):                               # forty beats
            effect.update(1 / 30, _audio(n))
            assert 0.0 <= effect._phase <= 1.0
        assert effect._count - start in (19, 20)
        effect.update(1 / 30, AudioData())
        for _ in range(30 * 6):                                # it runs on in silence
            effect.update(1 / 30, AudioData())
        assert effect._count - start >= 21
    finally:
        effect.destroy()


# -- Gumball Machine -----------------------------------------------------------

def test_gumballs_stay_in_the_globe_and_jump_on_the_beat(gl: Any) -> None:
    effect = _cls('gumball')(gl, W, H, {})
    try:
        prizes, was = 0, 0.0
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            far = np.hypot(*(effect._pos - (0.0, 0.215)).T)
            assert far.max() < 0.632 - 0.0735 + 0.03
            prizes += effect._prize[3] > was
            was = effect._prize[3]
        assert prizes >= 6
        for _ in range(30 * 5):
            effect.update(1 / 30, AudioData())
        calm = np.hypot(*effect._vel.T).mean()
        beat = _audio(0)
        effect.update(1 / 30, beat)
        assert np.hypot(*effect._vel.T).mean() > calm + 0.5
    finally:
        effect.destroy()


# -- Rock Blaster --------------------------------------------------------------

def test_rock_blaster_hits_what_it_aims_at_and_keeps_rocks_coming(gl: Any) -> None:
    effect = _cls('rock_blaster')(gl, W, H, {})
    try:
        hits = 0
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert np.isfinite(effect._rock).all() and (effect._place[:, 2] > 0.2).all()
            assert (np.diff(effect._rock[:, 2] / effect._size[effect._order]) >= -1e-9).all()
            if effect._shot == 1.0:
                hits += 1
                assert tuple(effect._aim[:2]) == tuple(effect._blast[:2])
        assert hits >= 60
    finally:
        effect.destroy()


# -- Chameleon -----------------------------------------------------------------

def test_chameleon_catches_flies_and_they_come_back(gl: Any) -> None:
    effect = _cls('chameleon')(gl, W, H, {})
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert 0.0 <= effect._reach <= 1.0
        assert effect._eaten >= 10
        for _ in range(30 * 4):
            effect.update(1 / 30, AudioData())
        assert effect._reach == 0.0 and (effect._flies[:, 2] == 1.0).all()
    finally:
        effect.destroy()


# -- Thunderhead ---------------------------------------------------------------

def test_thunder_never_strobes(gl: Any) -> None:
    effect = _cls('thunderhead')(gl, W, H, {})
    try:
        frantic, struck = AudioData(), []
        frantic.beat = 1.0
        for n in range(60 * 20):
            effect.update(1 / 60, frantic)
            if effect._flash == 1.0:
                struck.append(n)
        assert len(struck) >= 10 and min(np.diff(struck)) >= 40     # under 1.5 a second
    finally:
        effect.destroy()


# -- Stair Spring --------------------------------------------------------------

def test_stair_spring_lands_flat_on_every_tread(gl: Any) -> None:
    effect = _cls('stair_spring')(gl, W, H, {})
    try:
        landings, was, wrapped = 0, 0, False
        for n in range(30 * 90):
            effect.update(1 / 30, _audio(n))
            assert 0 <= effect._stair < 100 and np.hypot(*effect._cam) < 80.0
            if effect._stair != was:
                landings += 1
                wrapped |= effect._stair < was
                was = effect._stair
                x, y = effect._tread(was)
                assert effect._near[:2] == pytest.approx((x, y + 0.05))
        assert landings >= 100 and wrapped
    finally:
        effect.destroy()


# -- Spiro Gears ---------------------------------------------------------------

def test_spiro_gears_figures_close_and_follow_each_other(gl: Any) -> None:
    effect = _cls('spiro_gears')(gl, W, H, {})
    try:
        seen = set()
        for n in range(30 * 120):
            effect.update(1 / 30, _audio(n))
            ring, wheel, hole, turns = effect._gear
            seen.add((ring, wheel))
            lobes = ring * turns / wheel
            assert lobes == int(lobes) and 0.0 < hole < 1.0        # it closes on itself
            assert effect._inverse(effect._gear) * turns % lobes == 1
            assert 0.0 <= effect._pen <= np.pi * 2 * turns + 1e-6
        assert len(seen) >= 4
    finally:
        effect.destroy()


# -- Monster Truck -------------------------------------------------------------

def test_monster_truck_lands_square_on_the_next_car(gl: Any) -> None:
    effect = _cls('monster_truck')(gl, W, H, {})
    try:
        landings, wrapped, last = 0, False, effect._idx
        for n in range(30 * 100):
            effect.update(1 / 30, _audio(n))
            wrapped |= effect._idx < last
            last = effect._idx
            assert -0.4959 < effect._y < 0.6 and abs(effect._pitch) < 0.6   # never below the roof
            if effect._flat == 0.15:                  # the frame it touches down
                landings += 1
                assert effect._x == pytest.approx((effect._idx + 0.5) * 0.95)
        assert landings >= 100 and wrapped
    finally:
        effect.destroy()


# -- Claw Machine --------------------------------------------------------------

def test_claw_machine_wins_toys_and_refills(gl: Any) -> None:
    effect = _cls('claw_machine')(gl, W, H, {})
    try:
        for n in range(30 * 120):
            effect.update(1 / 30, _audio(n))
            assert -0.95 < effect._x < 1.1 and -0.5 < effect._y <= 0.42 + 1e-6
        assert effect._won >= 12
        # Only the toy being carried, and any still dropping in, are away from the pile.
        still = [i for i in range(16) if i != effect._goal and not effect._fall[i]]
        assert len(still) >= 14
        assert np.allclose(effect._toy[still, :2], effect._home[still], atol=1e-4)
    finally:
        effect.destroy()


# -- Knight Moves --------------------------------------------------------------

def test_knight_moves_tours_the_whole_board(gl: Any) -> None:
    effect = _cls('knight_moves')(gl, W, H, {})
    try:
        tours = 0
        for _ in range(3):
            tour = effect._plan()
            assert len(set(tour)) == 64
            assert all(sorted((abs(a - c), abs(b - d))) == [1, 2]
                       for (a, b), (c, d) in zip(tour, tour[1:]))
        was = 0.0
        for n in range(30 * 80):
            effect.update(1 / 30, _audio(n))
            assert (effect._cell > 0).sum() == effect._count or effect._wave > 0.0
            if effect._wave == 1.0 and was < 1.0:
                tours += 1
                assert (effect._cell > 0).all()
            was = effect._wave
        assert tours >= 2
    finally:
        effect.destroy()


# -- Buzzer Beater -------------------------------------------------------------

def test_buzzer_beater_never_misses(gl: Any) -> None:
    effect = _cls('buzzer_beater')(gl, W, H, {})
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert np.isfinite(effect._ball).all() and abs(effect._swing) < 3.0
            assert (effect._ball[:, 1] > -0.75).all()
        assert effect._made >= 115                        # two shots a second for a minute
    finally:
        effect.destroy()


# -- Cosmic Bowling ------------------------------------------------------------

def test_cosmic_bowling_rolls_strikes_and_racks_again(gl: Any) -> None:
    effect = _cls('cosmic_bowling')(gl, W, H, {})
    try:
        racks, was = 0, effect._state
        for n in range(30 * 90):
            effect.update(1 / 30, _audio(n))
            assert np.isfinite(effect._pos).all() and np.isfinite(effect._draw).all()
            racks += effect._state == 'drop' and was != 'drop'
            was = effect._state
        assert effect._strikes >= 10 and racks >= effect._strikes - 1
    finally:
        effect.destroy()


# -- Robo Boxing ---------------------------------------------------------------

def test_robo_boxing_knocks_down_and_starts_again(gl: Any) -> None:
    effect = _cls('robo_boxing')(gl, W, H, {})
    try:
        for n in range(30 * 120):
            effect.update(1 / 30, _audio(n))
            for bot in effect._bots:
                assert all(-1e-6 <= part <= 1.0 + 1e-6 for part in bot)
        assert effect._bouts >= 4
        assert effect._count > 0.0 or min(bot[3] for bot in effect._bots) > 0.0
    finally:
        effect.destroy()


# -- Umbrella Rain -------------------------------------------------------------

def test_umbrella_rain_starts_untangled_and_stays_on_the_street(gl: Any) -> None:
    effect = _cls('umbrella_rain')(gl, W, H, {})
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert np.isfinite(effect._umb).all()
            assert (np.abs(effect._umb[:, 0]) <= 2.2 + 1e-5).all()
            assert (np.abs(effect._umb[:, 1]) <= 1.02 + 1e-5).all()
    finally:
        effect.destroy()


# -- Night Traffic -------------------------------------------------------------

def test_night_traffic_recycles_cars_from_far_to_near(gl: Any) -> None:
    effect = _cls('night_traffic')(gl, W, H, {})
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            depth = effect._car[:, 1]
            assert (np.diff(depth) <= 0.0).all() and depth.min() > 0.3 and depth.max() < 32.0
            assert effect._gate[0] >= effect._gate[1] > 0.0
    finally:
        effect.destroy()


# -- Half Pipe -----------------------------------------------------------------

def test_half_pipe_is_smooth_and_changes_walls(gl: Any) -> None:
    effect = _cls('half_pipe')(gl, W, H, {})
    try:
        launches, was, last = [], effect._flying, (effect._x, effect._y)
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert math.hypot(effect._x - last[0], effect._y - last[1]) < 0.35    # never teleports
            last = effect._x, effect._y
            assert -0.81 < effect._y < 1.0 and abs(effect._x) < 1.13
            if effect._flying and not was:
                launches.append(effect._side)
            was = effect._flying
        assert len(launches) >= 20
        assert all(a == -b for a, b in zip(launches, launches[1:]))
    finally:
        effect.destroy()


# -- Cupid Arrow ---------------------------------------------------------------

def test_cupid_arrow_lands_on_the_heart(gl: Any) -> None:
    effect = _cls('cupid_arrow')(gl, W, H, {})
    try:
        landed = 0
        for n in range(30 * 40):
            effect.update(1 / 30, _audio(n))
            for i in range(3):
                if effect._arrow[i, 3] >= 1.0:
                    landed += 1
                    assert np.allclose(effect._arrow[i, :2], effect._goal[i], atol=1e-5)
            assert (effect._bit[:, 3] >= 0.0).all()
        assert landed > 100
    finally:
        effect.destroy()


# -- Wrecking Ball -------------------------------------------------------------

def test_wrecking_ball_smashes_a_finished_tower(gl: Any) -> None:
    effect = _cls('wrecking_ball')(gl, W, H, {})
    try:
        was, built = effect._smashed, effect._built
        for n in range(30 * 90):
            effect.update(1 / 30, _audio(n))
            assert np.isfinite(effect._brick).all() and (effect._pos[:, 1] >= -0.6801).all()
            if effect._smashed > was:
                assert was < 2 or built == 1.0       # the tower stood complete again
            was, built = effect._smashed, effect._built
        assert effect._smashed >= 30
    finally:
        effect.destroy()


# -- Burger Stack --------------------------------------------------------------

def test_burger_stack_is_built_bitten_and_replaced(gl: Any) -> None:
    effect = _cls('burger_stack')(gl, W, H, {})
    try:
        bites, was = 0, 0.0
        for n in range(30 * 120):
            effect.update(1 / 30, _audio(n))
            assert 1 <= len(effect._kind) <= 14 and effect._kind[0] == 0
            assert 7 not in effect._kind[:-1]        # nothing goes on top of the lid
            bites += effect._bite > was
            was = effect._bite
        assert effect._eaten >= 5 and bites >= effect._eaten
    finally:
        effect.destroy()


# -- Bubble Tea ----------------------------------------------------------------

def test_bubble_tea_keeps_loose_pearls_in_the_cup(gl: Any) -> None:
    effect = _cls('bubble_tea')(gl, W, H, {})
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            loose = effect._pos[effect._ride < 0.0]
            assert (np.abs(loose[:, 0]) < 0.46).all()
            assert (loose[:, 1] > 0.07).all() and (loose[:, 1] <= 1.0).all()
        assert effect._popped >= 50
    finally:
        effect.destroy()


# -- Neon Labyrinth ------------------------------------------------------------

def test_neon_labyrinth_never_runs_through_a_wall(gl: Any) -> None:
    effect = _cls('neon_labyrinth')(gl, W, H, {})
    try:
        turns, last = 0, None
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            back = 0.36
            for x, y in ((effect._x, effect._y),
                         (effect._x - back * math.cos(effect._head), effect._y - back * math.sin(effect._head))):
                assert effect._open[math.floor(y) % 16, math.floor(x) % 16]
            assert (effect._ways[0] - effect._came) % 4 != 2          # never doubles back
            turns += last is not None and effect._came != last
            last = effect._came
        assert effect._cells > 100 and turns > 20
    finally:
        effect.destroy()


# -- Star Swarm ----------------------------------------------------------------

def test_star_swarm_clears_waves_and_the_mothership(gl: Any) -> None:
    effect = _cls('star_swarm')(gl, W, H, {})
    try:
        for n in range(30 * 180):
            effect.update(1 / 30, _audio(n))
            assert np.isfinite(effect._bug).all() and abs(effect._x) <= 1.31
            assert -0.01 <= effect._boss[2] <= 1.0
        assert effect._kills >= 150 and effect._waves >= 8
    finally:
        effect.destroy()


# -- Typewriter ----------------------------------------------------------------

def test_typewriter_fills_pages(gl: Any) -> None:
    effect = _cls('typewriter')(gl, W, H, {})
    try:
        for n in range(30 * 90):
            effect.update(1 / 30, _audio(n))
            assert 0 <= effect._letter < 13 and 1 <= effect._row <= 8
            assert abs(effect._carriage) < 0.35
        assert effect._pages >= 1 and effect._typed >= 170
    finally:
        effect.destroy()


# -- Monkey Swing --------------------------------------------------------------

def test_monkey_swing_never_jumps_or_leaves_the_screen(gl: Any) -> None:
    effect = _cls('monkey_swing')(gl, W, H, {})
    try:
        last = effect._monk.copy()
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert (np.abs(effect._monk[:, 0]) < 2.6).all() and (np.abs(effect._monk[:, 1]) < 0.75).all()
            assert (np.abs(effect._monk[:, :2] - last[:, :2]) < 0.3).all()
            last = effect._monk.copy()
        assert effect._gait > 50
    finally:
        effect.destroy()


# -- Desert Worm ---------------------------------------------------------------

def test_desert_worm_rises_and_goes_back_down(gl: Any) -> None:
    effect = _cls('sand_worm')(gl, W, H, {})
    try:
        high, low = 0, 0
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            high += effect._up > 0.95
            low += effect._up < 0.05
        assert effect._rose >= 5 and high > 200 and low > 200
    finally:
        effect.destroy()


# -- Zip Zap -------------------------------------------------------------------

def test_zip_zap_keeps_opening_new_layers(gl: Any) -> None:
    effect = _cls('zip_zap')(gl, W, H, {})
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert np.isfinite((effect._slide, effect._spread, effect._tab)).all()
            assert effect._spread < 4.0
        assert effect._opened >= 5
    finally:
        effect.destroy()


# -- Pinball Planet ------------------------------------------------------------

def test_pinball_never_traps_a_ball(gl: Any) -> None:
    effect = _cls('pinball')(gl, W, H, {})
    try:
        still = np.zeros(len(effect._pos))
        last = effect._pos.copy()
        for n in range(30 * 90):
            effect.update(1 / 30, _audio(n))
            assert (np.abs(effect._pos[:, 0]) < 1.8).all() and (np.abs(effect._pos[:, 1]) < 1.3).all()
            moved = np.abs(effect._pos - last).sum(axis=1) > 0.002
            still = np.where(moved, 0.0, still + 1.0)
            assert still.max() < 75                      # 2.5 s
            last = effect._pos.copy()
        assert effect._hits > 60
    finally:
        effect.destroy()


# -- Anglerfish ----------------------------------------------------------------

def test_anglerfish_eats_and_the_school_refills(gl: Any) -> None:
    effect = _cls('anglerfish')(gl, W, H, {})
    try:
        for n in range(30 * 90):
            effect.update(1 / 30, _audio(n))
            assert np.isfinite(effect._small).all()
            assert (effect._small[:, 3] > 0.0).sum() >= 4
        assert effect._eaten >= 3
    finally:
        effect.destroy()


# -- Rodeo ---------------------------------------------------------------------

def test_rodeo_bucks_and_stays_in_the_ring(gl: Any) -> None:
    effect = _cls('rodeo')(gl, W, H, {})
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert abs(effect._x) < 0.5 and 0.0 <= effect._high < 0.3
        assert effect._bucks >= 40
    finally:
        effect.destroy()


# -- Brass Blast ---------------------------------------------------------------

def test_brass_blast_horns_point_up_and_take_turns(gl: Any) -> None:
    effect = _cls('brass_blast')(gl, W, H, {})
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert (np.sin(effect._horn[:, 2]) > 0.1).all()
            assert np.isfinite(effect._fly).all() and (effect._ring[:, 1] >= 0.0).all()
        assert effect._blasts >= 60
    finally:
        effect.destroy()


# -- Fireworks Harbor ----------------------------------------------------------

def test_fireworks_harbor_keeps_the_sky_busy(gl: Any) -> None:
    effect = _cls('fireworks_harbor')(gl, W, H, {})
    try:
        quiet = 0
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert (np.abs(effect._shell[:, 0]) < 1.4).all() and (np.abs(effect._shell[:, 1]) < 0.7).all()
            quiet += not (effect._shell[:, 2] >= 0.0).any()
        assert effect._bursts >= 40 and quiet < 150
    finally:
        effect.destroy()


# -- Mech March ----------------------------------------------------------------

def test_mech_march_steps_keep_one_foot_down(gl: Any) -> None:
    effect = _cls('mech_march')(gl, W, H, {})
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert min(effect._left, effect._right) == 0.0
            assert abs(effect._bob) < 0.06 and np.isfinite(effect._rocket).all()
        assert effect._steps >= 60
    finally:
        effect.destroy()


# -- Moonwalker ----------------------------------------------------------------

def test_moonwalker_glides_backward_without_jumps(gl: Any) -> None:
    effect = _cls('moonwalker')(gl, W, H, {})
    try:
        way = effect._way
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert effect._way > way
            assert all(abs(leg[0]) <= 0.131 for leg in effect._legs)
            way = effect._way
        assert effect._slides >= 40
    finally:
        effect.destroy()


# -- Popsicles -----------------------------------------------------------------

def test_popsicles_hop_and_land(gl: Any) -> None:
    effect = _cls('popsicles')(gl, W, H, {})
    try:
        high = 0.0
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert (effect._pop[:, 1] >= 0.0).all() and (effect._pop[:, 1] < 0.4).all()
            assert ((effect._pop[:, 3] > 0.75) & (effect._pop[:, 3] < 1.25)).all()
            high = max(high, float(effect._pop[:, 1].max()))
        assert high > 0.08
    finally:
        effect.destroy()


# -- Bell Tower ----------------------------------------------------------------

def test_bell_tower_swings_stay_bounded(gl: Any) -> None:
    effect = _cls('bell_tower')(gl, W, H, {})
    try:
        for n in range(30 * 90):
            effect.update(1 / 30, _audio(n))
            assert (np.abs(effect._swing) <= 0.85).all() and np.isfinite(effect._bird).all()
            assert (np.abs(effect._bird[:, 0]) < 2.3).all()
        assert effect._strikes >= 90
    finally:
        effect.destroy()


# -- Ice Cream Truck -----------------------------------------------------------

def test_ice_cream_truck_springs_settle(gl: Any) -> None:
    effect = _cls('ice_cream_truck')(gl, W, H, {})
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert -0.05 < effect._lift <= 0.10 and abs(effect._tilt) < 0.12
        assert effect._sold >= 60
    finally:
        effect.destroy()


# -- Meteor Shield -------------------------------------------------------------

def test_meteor_shield_lets_nothing_through(gl: Any) -> None:
    effect = _cls('meteor_shield')(gl, W, H, {})
    try:
        for n in range(30 * 90):
            effect.update(1 / 30, _audio(n))
            live = effect._rock[:, 3] > 0.0
            far = np.hypot(effect._rock[:, 0], effect._rock[:, 1])
            assert (far[live] > 0.55).all() and (far[live] < 2.6).all()
        assert effect._smashed >= 60 and effect._shot >= 40
    finally:
        effect.destroy()


# -- Bonsai --------------------------------------------------------------------

def test_bonsai_blossoms_ride_on_the_leaves(gl: Any) -> None:
    effect = _cls('bonsai')(gl, W, H, {})
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            home = effect._home[:, 0].astype(int)
            gap = np.hypot(*(effect._bloom[:, :2] - effect._pad[home, :2]).T)
            assert (gap <= 1.3 * effect._pad[home, 2]).all()
            assert ((effect._bloom[:, 2] >= 0.0) & (effect._bloom[:, 2] <= 1.0)).all()
        assert (effect._bloom[:, 2] > 0.5).sum() >= 8
    finally:
        effect.destroy()


# -- Storm Chaser --------------------------------------------------------------

def test_storm_chaser_keeps_its_cows_airborne(gl: Any) -> None:
    effect = _cls('storm_chaser')(gl, W, H, {})
    try:
        seen = np.zeros(9)
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            seen += effect._stuff[:, 2] > 0.0
            assert (effect._stuff[:, 1] > -0.65).all() and (np.abs(effect._stuff[:, 0]) < 2.2).all()
        assert (seen > 300).all() and effect._strikes >= 25
    finally:
        effect.destroy()


# -- Dragonfly Pond ------------------------------------------------------------

def test_dragonfly_pond_stays_over_the_water(gl: Any) -> None:
    effect = _cls('dragonfly_pond')(gl, W, H, {})
    try:
        for n in range(30 * 60):
            effect.update(1 / 30, _audio(n))
            assert (np.abs(effect._fly[:, 0]) < 1.8).all() and (np.abs(effect._fly[:, 1]) < 1.0).all()
            assert (np.abs(effect._koi[:, 0]) < 2.6).all() and (np.abs(effect._koi[:, 1]) < 1.6).all()
        assert effect._darts >= 100
    finally:
        effect.destroy()
