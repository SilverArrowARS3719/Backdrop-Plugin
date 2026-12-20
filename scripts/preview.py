#!/usr/bin/env python3
"""Renders backgrounds/*.svg to previews/*.png with macOS's built-in renderer (qlmanage).

    python3 scripts/preview.py

A preview is one still frame: the animation is not in it.
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile

root = pathlib.Path(__file__).parent.parent
src, out = root / 'backgrounds', root / 'previews'

if shutil.which('qlmanage') is None:
    sys.exit('qlmanage not found: previews need macOS. Open the .svg files in a browser instead.')

out.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    for svg in sorted(src.glob('*.svg')):
        # qlmanage draws a square: fit the whole 16:10 scene in it, then crop the bars off.
        fitted = pathlib.Path(tmp) / svg.name
        fitted.write_text(svg.read_text(encoding='utf-8').replace('xMidYMax slice', 'xMidYMid meet', 1), encoding='utf-8')
        subprocess.run(['qlmanage', '-t', '-s', '1600', '-o', tmp, str(fitted)], check=True, capture_output=True)
        png = pathlib.Path(tmp) / f'{svg.name}.png'
        if png.exists():
            subprocess.run(['sips', '-c', '1000', '1600', str(png)], check=True, capture_output=True)
        if not png.exists():
            print(f'{svg.stem}: no preview made')
            continue
        shutil.move(str(png), out / f'{svg.stem}.png')
        print(f'{svg.stem}: previews/{svg.stem}.png')

# One contact sheet of every scene: previews/_all.png
pngs = sorted(p for p in out.glob('*.png') if not p.name.startswith('_'))
cols, w, h = 6, 266, 166
rows = (len(pngs) + cols - 1) // cols
cells = ''.join(
    f'<image x="{i % cols * w}" y="{i // cols * (h + 28)}" width="{w}" height="{h}" href="{png.resolve().as_uri()}"/>'
    f'<text x="{i % cols * w + 8}" y="{i // cols * (h + 28) + h + 20}" font-size="16" fill="#fff" font-family="Helvetica">{png.stem}</text>'
    for i, png in enumerate(pngs))
sheet_h = rows * (h + 28)
with tempfile.TemporaryDirectory() as tmp:
    sheet = pathlib.Path(tmp) / '_all.svg'
    sheet.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="{sheet_h}" viewBox="0 0 1600 {sheet_h}">'
                     f'<rect width="1600" height="{sheet_h}" fill="#111"/>{cells}</svg>', encoding='utf-8')
    subprocess.run(['qlmanage', '-t', '-s', '2000', '-o', tmp, str(sheet)], check=True, capture_output=True)
    made = pathlib.Path(tmp) / '_all.svg.png'
    if made.exists():
        shutil.move(str(made), out / '_all.png')
        print('contact sheet: previews/_all.png')
