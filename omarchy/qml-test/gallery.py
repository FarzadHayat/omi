"""Render every mascot look in every phase to a PNG, offscreen (see gallery.qml).

    python3 omarchy/qml-test/gallery.py [out.png] [--only owl,cat] [--light] [--hero speaking]
    python3 omarchy/qml-test/gallery.py pointers.png --pointers   (see pointer-gallery.qml)
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHELL = Path("/usr/share/omarchy/shell")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default="mascots.png")
    ap.add_argument("--only", default="")
    ap.add_argument("--light", action="store_true")
    ap.add_argument("--hero", default="idle")
    ap.add_argument("--delay", default="1600")
    ap.add_argument("--pointers", action="store_true", help="how each look points, clicks, types and scrolls")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    with tempfile.TemporaryDirectory(prefix="omi-gallery-") as tmp:
        cfg = Path(tmp) / "cfg"
        shutil.copytree(SHELL / "Commons", cfg / "Commons")
        shutil.copytree(HERE.parent / "plugin", cfg / "plugin")
        shutil.copy(HERE / ("pointer-gallery.qml" if args.pointers else "gallery.qml"), cfg / "shell.qml")
        run = Path(tmp) / "run"
        run.mkdir(mode=0o700)
        env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE")}
        env.update(QT_QPA_PLATFORM="offscreen", XDG_RUNTIME_DIR=str(run), OMARCHY_PATH="/usr/share/omarchy",
                   OMI_GALLERY_OUT=str(out), OMI_GALLERY_ONLY=args.only, OMI_GALLERY_HERO=args.hero,
                   OMI_GALLERY_THEME="light" if args.light else "dark", OMI_GALLERY_DELAY=args.delay)
        res = subprocess.run(["quickshell", "-p", str(cfg)], env=env, capture_output=True, text=True, timeout=60)
    log = res.stdout + res.stderr
    noise = [line for line in log.splitlines() if "HYPRLAND_INSTANCE_SIGNATURE" not in line and "PeerClosed" not in line and "qmlscanner" not in line and "window masks" not in line
             if any(w in line for w in ("Error", "error", "WARN", "Invalid", "is not a type", "Cannot", "Unable"))]
    if noise:
        print("\n".join(noise[:40]), file=sys.stderr)
    if "GALLERY SAVED" not in log:
        print(log[-3000:], file=sys.stderr)
        return 1
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
