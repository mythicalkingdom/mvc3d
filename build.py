#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the Windows GUI program with PyInstaller (run with a Windows Python, or under wine).

    python build.py          # clean + build  ->  dist/3DMKVConverter.exe
    python build.py clean    # just remove build artifacts

The decoder (build/decoder/edge264mvc_test.exe + edge264mvc.2.dll) is not part of this exe: the
installer (packaging/win/mvc3d.iss) puts it next to the program, where mvc3d.py looks for it.
packaging/win/build-win.sh does the whole job (decoder, exe, installer) on Linux.
"""
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

APP_NAME = "3DMKVConverter"
ENTRY_POINT = "mvc3d_gui.py"            # imports mvc3d.py, tk_style.py and version.py
ICON_FILE = "icons/mvc3d.ico"
DATA_FILES = [("mvc3d.png", ".")]


def clean():
    for d in ("build/pyinstaller", "dist"):
        shutil.rmtree(d, ignore_errors=True)
    for p in Path(".").rglob("__pycache__"):
        shutil.rmtree(p, ignore_errors=True)


def build():
    print(f"Building {APP_NAME} for {platform.system()}...")
    cmd = [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "--onefile", "--windowed",
           "--name", APP_NAME, "--workpath", "build/pyinstaller", "--specpath", "build/pyinstaller",
           "--distpath", "dist"]
    root = Path(__file__).resolve().parent
    if (root / ICON_FILE).exists():
        cmd += ["--icon", str(root / ICON_FILE)]
    sep = ";" if platform.system() == "Windows" else ":"         # PyInstaller's separator
    for src, dest in DATA_FILES:
        cmd += ["--add-data", f"{root / src}{sep}{dest}"]
    cmd += ["--paths", str(root)]
    if platform.system() == "Windows":
        cmd.append("--noupx")           # UPX-packed exes trigger more antivirus false positives
    cmd.append(str(root / ENTRY_POINT))
    r = subprocess.run(cmd)
    if r.returncode:
        sys.exit(r.returncode)
    print(f"\nBuild complete: dist/{APP_NAME}.exe" if platform.system() == "Windows" else "\nBuild complete: dist/")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "clean":
        clean()
    else:
        clean()
        build()
