from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

from gearshift import __version__

root = Path.cwd()
numbers = tuple(int(n) for n in __version__.split(".")) + (0,) * (4 - len(__version__.split(".")))
version = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[StringFileInfo([StringTable("040904B0", [
        StringStruct("ProductName", "Gearshift"),
        StringStruct("FileDescription", "Gearshift"),      # the name Task Manager shows
        StringStruct("FileVersion", __version__),
        StringStruct("ProductVersion", __version__),
        StringStruct("LegalCopyright", "GPL-3.0-or-later"),
    ])]), VarFileInfo([VarStruct("Translation", [0x0409, 1200])])])

analysis = Analysis(
    [str(root / "gearshift/launcher.py")],
    pathex=[str(root)],
    datas=[(str(root / "gearshift/gui/gearshift.svg"), "gearshift/gui"), (str(root / "LICENSE"), ".")],
)
console = Analysis([str(root / "packaging/windows/gearshiftd.py")], pathex=[str(root)])


def exe(a, name, **options):
    return EXE(PYZ(a.pure), a.scripts, [], exclude_binaries=True, name=name, version=version, upx=False,
               icon=str(root / "build/windows/gearshift.ico"), **options)


COLLECT(
    exe(analysis, "Gearshift", console=False),
    exe(console, "gearshiftd", console=True),       # for --probe and traces in a terminal
    analysis.binaries, analysis.datas, console.binaries, console.datas,
    name="Gearshift", upx=False,
)
