#!/usr/bin/env python3
"""Turn the EXR frames of render.py into finished PNG frames: star glare on the real flashes, tone mapping, grading.

    python video/finish.py frames/ png/ [--glare 0.45] [--flash 9] [--exposure 1.0]
Rendering keeps real light values, so the look can be changed here in seconds without rendering again.
"""
import argparse
import glob
import os
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import OpenEXR
from PIL import Image
from scipy.fft import irfft2, next_fast_len, rfft2


def star(size, scale):
    """Glare of a camera lens: hot core, soft halo and fine uneven rays."""
    c = np.arange(size) - size // 2
    x, y = np.meshgrid(c, c)
    r, a = np.hypot(x, y) / scale + 1e-6, np.arctan2(y, x)
    k = 1.0 * np.exp(-(r / 1.6) ** 2) + 0.055 * np.exp(-r / 7) + 0.010 * np.exp(-r / 22)
    rng = np.random.default_rng(3)
    rays = [(0.12, 1.0, 30), (0.12 + np.pi / 2, 0.8, 26)] + [(rng.uniform(0, np.pi), rng.uniform(0.15, 0.4), rng.uniform(9, 19)) for _ in range(9)]
    for ang, amp, length in rays:
        across = np.abs(np.sin(a - ang)) * r
        k += 0.30 * amp * np.exp(-(across / 0.75) ** 2) * np.exp(-r / length)
    return k / k.sum()


def neutral(c):
    """Khronos PBR Neutral: keeps the colour of gold and stones true, rolls off only the highlights."""
    x = c.min(-1, keepdims=True)
    c = c - np.where(x < 0.08, x - 6.25 * x * x, 0.04)
    peak = np.maximum(c.max(-1, keepdims=True), 1e-6)
    start = 0.76
    new = 1 - (1 - start) ** 2 / (peak + 1 - 2 * start)
    g = 1 - 1 / (0.15 * (peak - new) + 1)
    return np.where(peak < start, c, c * new / peak * (1 - g) + new * g)


def finish(job):
    src, dst, glare, exposure, bar = job
    img = OpenEXR.File(src).channels()["RGB"].pixels.astype(np.float32) * exposure
    h, w, _ = img.shape
    if glare:
        lum = img.max(-1, keepdims=True)
        flash = img * np.clip((lum - bar) / (2.7 * bar), 0, 1)                 # only real flashes, not merely white facets
        flash *= np.minimum(1, 70 / np.maximum(lum, 1e-6))         # a cap: one facet must not white out the frame
        scale = h / 960
        size = int(420 * scale) | 1
        k = star(size, scale)
        fh, fw = next_fast_len(h + size), next_fast_len(w + size)
        f = irfft2(rfft2(flash, (fh, fw), axes=(0, 1)) * rfft2(k, (fh, fw))[..., None], (fh, fw), axes=(0, 1))
        o = size // 2
        img = np.minimum(img, 14) + glare * np.maximum(f[o:o + h, o:o + w], 0)
    out = np.clip(neutral(np.maximum(img, 0)), 0, 1)
    out = np.where(out <= 0.0031308, 12.92 * out, 1.055 * out ** (1 / 2.4) - 0.055)
    out += (np.random.default_rng(0).random(out.shape) - 0.5) / 255  # dither: no banding in the dark gradients
    Image.fromarray((np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8)).save(dst)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src"); ap.add_argument("dst")
    ap.add_argument("--glare", type=float, default=0.45)
    ap.add_argument("--flash", type=float, default=9.0, help="how bright a facet must be to flare; lower gives more stars")
    ap.add_argument("--exposure", type=float, default=1.0)
    a = ap.parse_args()
    os.makedirs(a.dst, exist_ok=True)
    jobs = [(f, os.path.join(a.dst, os.path.basename(f)[:-4] + ".png"), a.glare, a.exposure, a.flash)
            for f in sorted(glob.glob(os.path.join(a.src, "*.exr")))]
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(finish, jobs))
    print("%d frames" % len(jobs))


if __name__ == "__main__":
    main()
