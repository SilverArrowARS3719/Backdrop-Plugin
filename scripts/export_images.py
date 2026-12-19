"""Exports backgrounds/*.svg to images/*.jpg (1920x1200), for tools that take an ordinary image:
editor background extensions (Antigravity, VS Code) and terminal apps (for Grok Build, Codex CLI).
Needs macOS (qlmanage and sips). Run: python3 scripts/export_images.py"""
import pathlib, shutil, subprocess, sys, tempfile

root = pathlib.Path(__file__).resolve().parent.parent
src, out = root / 'backgrounds', root / 'images'
if shutil.which('qlmanage') is None:
    sys.exit('qlmanage not found: this export needs macOS.')
out.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    for svg in sorted(src.glob('*.svg')):
        # qlmanage draws a square: fit the whole 16:10 scene in it, then crop the bars off.
        fitted = pathlib.Path(tmp) / svg.name
        fitted.write_text(svg.read_text(encoding='utf-8').replace('xMidYMid slice', 'xMidYMid meet', 1), encoding='utf-8')
        subprocess.run(['qlmanage', '-t', '-s', '1920', '-o', tmp, str(fitted)], check=True, capture_output=True)
        png = pathlib.Path(tmp) / f'{svg.name}.png'
        if not png.exists():
            print(f'{svg.stem}: not exported')
            continue
        jpg = out / f'{svg.stem}.jpg'
        subprocess.run(['sips', '-c', '1200', '1920', str(png)], check=True, capture_output=True)
        subprocess.run(['sips', '-s', 'format', 'jpeg', '-s', 'formatOptions', '82', str(png), '--out', str(jpg)],
                       check=True, capture_output=True)
        print(f'{jpg.name}: {jpg.stat().st_size // 1024} KB')
