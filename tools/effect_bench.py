"""Look at an effect without opening a window: stills, cost and stream quality.

Renders fifteen seconds of an effect offscreen (EGL, no window, no audio) to a
synthetic 126 BPM track, then writes a contact sheet of six stills and reports:

- GPU time per frame and Python time per ``update()``;
- with ``--encode``, how it survives a live stream: the SSIM of six seconds
  encoded with x264 at ``--kbps`` (default 4500, 1080p30) against the original.
  For scale: Plasma 0.996, Tron Grid 0.98, Particle Storm 0.43.

    python tools/effect_bench.py drop-ins/effects-new/pulsar.py --out /some/dir --encode

Run it from the checkout whose core package the effect should use.  Needs
ffmpeg for ``--encode``.
"""
from __future__ import annotations

import argparse
import importlib.util
import inspect
import logging
import subprocess
import sys
import time
from pathlib import Path

import moderngl
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from unicornviz.effects.base import AudioData, BaseEffect  # noqa: E402

log = logging.getLogger('effect_bench')
W, H, FPS = 1920, 1080, 30
STILLS = (1.0, 4.0, 7.4, 9.1, 11.6, 14.9)       # seconds
ENCODED = range(7 * FPS, 13 * FPS)              # frames


class Song:
    """Kick, offbeat hats and a build into a drop every sixteen seconds."""

    def __init__(self) -> None:
        self.t, self._beat = 0.0, -1
        self._rng = np.random.default_rng(3)
        self._bands = np.zeros(64)
        self.audio = AudioData()

    def step(self, dt: float) -> AudioData:
        self.t += dt
        pos = self.t * 126.0 / 60.0
        frac, a = pos % 1.0, self.audio
        part = (self.t % 16.0) / 16.0
        hot = 1.0 if part > 0.5 else 0.35 + 0.6 * part
        a.beat, self._beat = float(int(pos) != self._beat), int(pos)
        kick = float(np.exp(-frac * 5.0)) * hot
        hat = float(np.exp(-((frac + 0.5) % 1.0) * 9.0)) * hot
        a.bass = a.bass_n = min(1.0, 0.15 + 0.85 * kick)
        a.mid = a.mid_n = float(np.clip(0.35 + 0.3 * np.sin(self.t * 1.7) * hot + 0.2 * hat, 0.0, 1.0))
        a.treble = a.treble_n = min(1.0, 0.15 + 0.8 * hat)
        x = np.linspace(0.0, 1.0, 64)
        want = (np.exp(-x * 9.0) * kick + 0.5 * np.exp(-((x - 0.8) / 0.15) ** 2) * hat
                + 0.55 * np.exp(-((x - 0.35 - 0.1 * np.sin(self.t)) / 0.12) ** 2) * hot)
        self._bands += (want + 0.05 * self._rng.random(64) - self._bands) * 0.4
        a.bands[:] = self._bands
        a.fft[:] = np.interp(np.linspace(0.0, 1.0, a.fft.size), x, self._bands)
        a.waveform[:] = 0.5 * np.sin(np.arange(512) * 0.05 + self.t * 9.0) * kick
        return a


def load(path: Path) -> type[BaseEffect]:
    """The effect class defined in *path*."""
    spec = importlib.util.spec_from_file_location('benched_effect', path)
    if spec is None or spec.loader is None:
        raise ImportError(f'cannot load {path}')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for _, obj in inspect.getmembers(module, inspect.isclass):
        if issubclass(obj, BaseEffect) and obj.__module__ == 'benched_effect':
            return obj
    raise ValueError(f'no effect in {path}')


def stream_ssim(frames: list[bytes], work: Path, kbps: int) -> str:
    """SSIM of *frames* after an x264 encode at *kbps*."""
    ref, enc = work.with_suffix('.ref.mp4'), work.with_suffix('.enc.mp4')
    x264 = ['-threads', '4', '-c:v', 'libx264', '-pix_fmt', 'yuv420p']
    try:
        subprocess.run(
            ['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
             '-r', str(FPS), '-i', '-', '-vf', 'vflip', *x264, '-preset', 'ultrafast', '-crf', '8', str(ref)],
            input=b''.join(frames), check=True)
        subprocess.run(
            ['ffmpeg', '-v', 'error', '-y', '-i', str(ref), *x264, '-preset', 'veryfast', '-b:v', f'{kbps}k',
             '-maxrate', f'{kbps}k', '-bufsize', f'{2 * kbps}k', '-g', str(2 * FPS), str(enc)], check=True)
        out = subprocess.run(['ffmpeg', '-i', str(enc), '-i', str(ref), '-lavfi', 'ssim', '-f', 'null', '-'],
                             capture_output=True, text=True, check=True).stderr
        return out.split('All:')[-1].split()[0]
    finally:
        ref.unlink(missing_ok=True)
        enc.unlink(missing_ok=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('effect', type=Path, help='path of the effect file')
    ap.add_argument('--out', type=Path, required=True, help='folder for the contact sheet')
    ap.add_argument('--encode', action='store_true', help='also measure stream quality')
    ap.add_argument('--kbps', type=int, default=4500)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    args.out.mkdir(parents=True, exist_ok=True)
    cls = load(args.effect)
    ctx = moderngl.create_standalone_context(require=330, backend='egl')
    target = ctx.framebuffer([ctx.texture((W, H), 4)])
    effect, song = cls(ctx, W, H, {}), Song()
    gpu, cpu, stills, frames = [], [], [], []
    for n in range(15 * FPS):
        audio = song.step(1.0 / FPS)
        t0 = time.perf_counter()
        effect.update(1.0 / FPS, audio)
        cpu.append(time.perf_counter() - t0)
        target.use()
        ctx.clear(0.0, 0.0, 0.0, 1.0)
        ctx.finish()
        t0 = time.perf_counter()
        effect.render()
        ctx.finish()
        gpu.append(time.perf_counter() - t0)
        still = len(stills) < len(STILLS) and song.t >= STILLS[len(stills)]
        if still or (args.encode and n in ENCODED):
            pixels = target.read(components=3, alignment=1)
            if still:
                image = Image.frombytes('RGB', (W, H), pixels).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
                stills.append(image.resize((800, 450), Image.Resampling.LANCZOS))
            if args.encode and n in ENCODED:
                frames.append(pixels)
    error = ctx.error
    effect.destroy()
    sheet = Image.new('RGB', (1600, 1350))
    for i, image in enumerate(stills):
        sheet.paste(image, (800 * (i % 2), 450 * (i // 2)))
    out = args.out / f'{args.effect.stem}.png'
    sheet.save(out)
    ssim = stream_ssim(frames, args.out / args.effect.stem, args.kbps) if args.encode else '-'
    gpu_ms, cpu_ms = np.array(gpu) * 1000.0, np.array(cpu) * 1000.0
    log.info('%s: gpu %.1f ms median, %.1f p95 | update %.2f ms median, %.1f max | %s | SSIM %s | %s',
             cls.NAME, np.median(gpu_ms), np.percentile(gpu_ms, 95), np.median(cpu_ms), cpu_ms.max(),
             error, ssim, out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
