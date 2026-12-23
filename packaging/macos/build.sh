#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")/../.."
if [[ "$(uname -s)" != Darwin ]]; then
    echo "Build Gearshift.app on macOS." >&2
    exit 1
fi

python_bin="${GEARSHIFT_PYTHON:-.venv/bin/python}"
mkdir -p build/macos/Gearshift.iconset dist
QT_QPA_PLATFORM=offscreen "$python_bin" - <<'PY'
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

app = QGuiApplication([])
svg = QSvgRenderer("gearshift/gui/gearshift.svg")
if not svg.isValid():
    raise SystemExit("Could not load Gearshift's icon")
for size in (16, 32, 128, 256, 512):
    for scale, suffix in ((1, ""), (2, "@2x")):
        image = QImage(size * scale, size * scale, QImage.Format_ARGB32)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        svg.render(painter)
        painter.end()
        if not image.save(f"build/macos/Gearshift.iconset/icon_{size}x{size}{suffix}.png"):
            raise SystemExit("Could not save Gearshift's icon")
PY
iconutil -c icns build/macos/Gearshift.iconset -o build/macos/Gearshift.icns
"$python_bin" -m PyInstaller --noconfirm --workpath build/macos/pyinstaller packaging/macos/Gearshift.spec
codesign --verify --deep --strict dist/Gearshift.app

version="$("$python_bin" -c 'from gearshift import __version__; print(__version__)')"
arch="$(lipo -archs dist/Gearshift.app/Contents/MacOS/Gearshift)"
arch="${arch// /-}"
dmg="dist/Gearshift-$version-macOS-$arch-Installer.dmg"
staging="$(mktemp -d "$PWD/build/macos/dmg.XXXXXXXX")"
trap 'rm -rf "$staging"' EXIT
"$python_bin" -m dmgbuild -s packaging/macos/dmg_settings.py "Install Gearshift" "$staging/Installer.dmg"
hdiutil verify "$staging/Installer.dmg"
mv "$staging/Installer.dmg" "$dmg"
echo "Installer: $dmg"
