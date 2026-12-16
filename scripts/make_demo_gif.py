"""Assemble Playwright frames (frontend/test-results/demo-frames/NNNN-<hold>.png) into docs/screenshots/demo.gif.

The `<hold>` suffix repeats a frame so key moments stay on screen. Usage: python scripts/make_demo_gif.py
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def build(frames_dir: Path, out: Path, width: int, frame_ms: int) -> int:
    """Write the GIF; return the number of distinct frames used."""
    files = sorted(frames_dir.glob("*.png"))
    if not files:
        raise SystemExit(f"no frames in {frames_dir} — run `make screenshots` first")
    images, durations = [], []
    for f in files:
        hold = int(f.stem.split("-")[1])
        im = Image.open(f).convert("RGB")
        im = im.resize((width, round(im.height * width / im.width)), Image.Resampling.LANCZOS)
        images.append(im.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE))
        durations.append(frame_ms * hold)
    out.parent.mkdir(parents=True, exist_ok=True)
    images[0].save(out, save_all=True, append_images=images[1:], duration=durations, loop=0, optimize=True)
    return len(images)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--frames", type=Path, default=ROOT / "frontend/test-results/demo-frames")
    parser.add_argument("--out", type=Path, default=ROOT / "docs/screenshots/demo.gif")
    parser.add_argument("--width", type=int, default=960)
    parser.add_argument("--frame-ms", type=int, default=120)
    args = parser.parse_args()
    n = build(args.frames, args.out, args.width, args.frame_ms)
    print(f"{args.out} ({n} frames, {args.out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
