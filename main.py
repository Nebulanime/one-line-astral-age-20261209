#!/usr/bin/env python3
"""Astral Age Sprint — make.fun entrypoint (standard library only).

The video itself is pre-rendered and committed in this repository as
``video.mp4`` (60 s, 720x1280, H.264 + AAC), together with ``keyframes.jpg``:
the sheet of 8 stills made from it with the exact commands in the
competition kit. This program only hands that sheet to the grader: it
copies ``keyframes.jpg`` to ``/output/entry.png`` (or
``$MAKEFUN_OUTPUT_DIR/entry.png``) and prints that path.

It deliberately imports nothing beyond the standard library and needs no
network, no numpy, no Pillow and no ffmpeg: the grader sandbox has none of
those, only stock Python and 60 seconds, so rendering the video here would
fail. The program that made the video is ``render_video.py`` in this same
repository (run on our own machine, with numpy / Pillow / ffmpeg).
"""

import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    src = os.path.join(HERE, "keyframes.jpg")
    if not os.path.isfile(src):
        print("error: keyframes.jpg missing from repository", file=sys.stderr)
        return 1
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "entry.png")
    shutil.copyfile(src, out)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
