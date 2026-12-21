"""Combine per-color screenshots into one labeled sheet per outfit.

usage: python -I contact_sheet.py <shots_dir> <out_dir> [--cols N] [--crop-top PX] [--crop-bottom PX]
<shots_dir>/<avatar>/<variant>.png  ->  <out_dir>/<avatar>.png
Needs Pillow.
"""
import argparse
import os
import sys

from PIL import Image, ImageDraw, ImageFont


def font(size):
    for f in ("C:/Windows/Fonts/meiryo.ttc", "C:/Windows/Fonts/YuGothM.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc"):
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("shots")
    ap.add_argument("out")
    ap.add_argument("--cols", type=int, default=5)
    ap.add_argument("--crop-top", type=int, default=0)
    ap.add_argument("--crop-bottom", type=int, default=0)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    f = font(22)
    for avatar in sorted(os.listdir(a.shots)):
        d = os.path.join(a.shots, avatar)
        if not os.path.isdir(d):
            continue
        files = sorted(x for x in os.listdir(d) if x.lower().endswith(".png"))
        if not files:
            continue
        imgs = []
        for x in files:
            im = Image.open(os.path.join(d, x)).convert("RGB")
            im = im.crop((0, a.crop_top, im.width, im.height - a.crop_bottom))
            imgs.append((os.path.splitext(x)[0], im))
        cw, ch = imgs[0][1].size
        cols = min(a.cols, len(imgs))
        rows = (len(imgs) + cols - 1) // cols
        label_h = 34
        sheet = Image.new("RGB", (cols * cw, rows * (ch + label_h)), "white")
        dr = ImageDraw.Draw(sheet)
        for i, (name, im) in enumerate(imgs):
            x, y = (i % cols) * cw, (i // cols) * (ch + label_h)
            sheet.paste(im, (x, y + label_h))
            dr.text((x + 8, y + 4), f"{i + 1}. {name}", fill="black", font=f)
        p = os.path.join(a.out, avatar + ".png")
        sheet.save(p)
        print(p)


if __name__ == "__main__":
    sys.exit(main())
