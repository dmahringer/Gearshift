import os
import sysconfig
from pathlib import Path

from gearshift import __version__

root = Path.cwd()
macos_targets = ["15.0", sysconfig.get_config_var("MACOSX_DEPLOYMENT_TARGET") or "0.0",
                 os.environ.get("GEARSHIFT_MACOS_MIN_VERSION", "0.0")]
minimum_macos = max(macos_targets, key=lambda version: tuple(int(part) for part in version.split(".")))

analysis = Analysis(
    [str(root / "gearshift/launcher.py")],
    pathex=[str(root)],
    datas=[(str(root / "gearshift/gui/gearshift.svg"), "gearshift/gui"), (str(root / "LICENSE"), ".")],
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="Gearshift",
    console=False,
)
files = COLLECT(exe, analysis.binaries, analysis.datas, name="Gearshift")
app = BUNDLE(
    files,
    name="Gearshift.app",
    icon=str(root / "build/macos/Gearshift.icns"),
    bundle_identifier="io.github.dmahringer.gearshift",
    version=__version__,
    info_plist={
        "CFBundleDisplayName": "Gearshift",
        "CFBundleVersion": __version__,
        "LSMinimumSystemVersion": minimum_macos,
        "NSHighResolutionCapable": True,
    },
)
