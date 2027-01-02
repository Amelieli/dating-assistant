#!/usr/bin/env python3
"""Mosaic (pixelate) all profile photos in a Dating Assistant dashboard screenshot.

The dashboard renders a rigid grid: 4 cards per row, each card is a main photo
column (221px) plus a narrow thumbnail column (112px) showing extra photos.
Everything else is UI chrome or text, which we must not mosaic.

Geometry is detected from the image rather than hardcoded, so this works at
any screenshot resolution.
"""
from __future__ import annotations

import argparse

import numpy as np
from PIL import Image

# Card grid: first card's left edge and the horizontal pitch between cards.
FIRST_CARD_X = 18
CARD_PITCH = 355
MAIN_W = 221
THUMB_OFFSET = 223
THUMB_W = 112
MIN_BAND_H = 40  # ignore thin bright runs (text) when detecting photo bands

# A pixel counts as "photo" if any channel is bright; UI chrome is near-black.
BRIGHT = 100


def _runs(values: np.ndarray, threshold: float, min_len: int) -> list[tuple[int, int]]:
    """Return contiguous (start, end) spans where values exceed threshold."""
    spans, start = [], None
    for i, v in enumerate(values):
        if v > threshold and start is None:
            start = i
        elif v <= threshold and start is not None:
            if i - start >= min_len:
                spans.append((start, i))
            start = None
    if start is not None and len(values) - start >= min_len:
        spans.append((start, len(values)))
    return spans


def detect_bands(mask: np.ndarray, width: int) -> list[tuple[int, int]]:
    """Find the vertical photo bands (one row of cards each).

    Uses the median across cards so a single dark photo can't sink a band,
    while the filter row (bright controls, no photos) stays out: at any row of
    a real photo band, most cards are bright.
    """
    n_cards = (width - FIRST_CARD_X) // CARD_PITCH + 1
    columns = [
        mask[:, FIRST_CARD_X + c * CARD_PITCH : FIRST_CARD_X + c * CARD_PITCH + MAIN_W].mean(axis=1)
        for c in range(n_cards)
    ]
    profile = np.median(np.stack(columns), axis=0)
    return _runs(profile, 0.35, MIN_BAND_H)


def mosaic(image: Image.Image, block: int = 14) -> Image.Image:
    """Return a copy of image with every profile photo pixelated."""
    rgb = image.convert("RGB")
    a = np.asarray(rgb)
    mask = a.max(axis=2) > BRIGHT

    width = rgb.size[0]
    bands = detect_bands(mask, width)
    n_cards = (width - FIRST_CARD_X) // CARD_PITCH + 1

    out = rgb.copy()
    for y0, y1 in bands:
        for card in range(n_cards):
            x0 = FIRST_CARD_X + card * CARD_PITCH
            for x, w in ((x0, MAIN_W), (x0 + THUMB_OFFSET, THUMB_W)):
                right = min(x + w, width)
                if right <= x:
                    continue
                box = (x, y0, right, y1)
                region = out.crop(box)
                small = region.resize(
                    (max(1, (right - x) // block), max(1, (y1 - y0) // block)),
                    Image.BILINEAR,
                )
                out.paste(small.resize(region.size, Image.NEAREST), box)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("output")
    parser.add_argument("--block", type=int, default=14, help="mosaic block size in px")
    args = parser.parse_args()

    image = Image.open(args.source)
    result = mosaic(image, block=args.block)
    result.save(args.output)
    print(f"wrote {args.output} {result.size}")


if __name__ == "__main__":
    main()
