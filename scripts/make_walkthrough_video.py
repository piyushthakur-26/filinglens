"""Convert the Playwright walkthrough recording (WebM) to docs/screenshots/filinglens-walkthrough.mp4.

H.264 + faststart so GitHub and browsers play it inline. Usage: `make walkthrough`.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import imageio_ffmpeg  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend/test-results/walkthrough-walkthrough-screenshots/video.webm"
OUT = ROOT / "docs/screenshots/filinglens-walkthrough.mp4"


def main() -> None:
    if not SRC.exists():
        raise SystemExit(f"no recording at {SRC}: run the walkthrough spec first")
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(SRC), "-c:v", "libx264",
           "-pix_fmt", "yuv420p", "-crf", "26", "-preset", "slow", "-movflags", "+faststart", "-an", str(OUT)]  # fmt: skip
    subprocess.run(cmd, check=True)  # noqa: S603 - fixed arguments, bundled ffmpeg
    print(f"{OUT} ({OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
