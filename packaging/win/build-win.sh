#!/bin/bash
# Build the Windows program on Linux: the decoder with MinGW, the exe with PyInstaller under wine,
# and (with "installer") the setup program with Inno Setup under wine.
#   packaging/win/build-win.sh              build/decoder/*, dist/3DMKVConverter.exe
#   packaging/win/build-win.sh installer    that, and dist/installer/mvc3d_setup.exe
#
# PyInstaller cannot cross-compile, so it runs inside wine with a Windows Python (same approach as
# ~/video_cleanup/tools/build-win.sh).  Wine prefix, in this order: $MVC_WINEPREFIX, an existing
# ~/.local/share/video_cleanup-wine (already has Windows Python + PyInstaller), else a new private
# one at ~/.local/share/mvc3d-wine (about 500 MB: Windows Python from python.org, PyInstaller from PyPI).
# Inno Setup 6 or 7 must be installed in INNO_PREFIX (default ~/.wine) or give ISCC=/path/ISCC.exe.
# Needs: wine, gcc-mingw-w64-x86-64, make, git.
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT=$PWD
PYVER=${PYVER:-3.11.9}
command -v wine >/dev/null || { echo "wine is not installed (apt install wine)" >&2; exit 1; }
command -v x86_64-w64-mingw32-gcc >/dev/null || { echo "apt install gcc-mingw-w64-x86-64" >&2; exit 1; }

# --- the decoder: edge264mvc_test.exe + edge264mvc.2.dll (plain x86-64 plus v2/v3/v4 picked at run time)
echo "== decoder (MinGW)"
SRC=$(mktemp -d); trap 'rm -rf "$SRC"' EXIT
git -C tools/edge264-mvc archive HEAD | tar -x -C "$SRC"
make -C "$SRC" -j"$(nproc)" OS=windows CC=x86_64-w64-mingw32-gcc CFLAGS="-march=x86-64 -mtune=generic" \
     VARIANTS=x86-64-v2,x86-64-v3,x86-64-v4 >/dev/null
x86_64-w64-mingw32-strip --strip-unneeded "$SRC/edge264mvc_test.exe" "$SRC/edge264mvc.2.dll"
mkdir -p build/decoder
cp "$SRC/edge264mvc_test.exe" "$SRC/edge264mvc.2.dll" build/decoder/
echo "build/decoder: $(ls build/decoder | tr '\n' ' ')"

# --- Windows Python + PyInstaller
export WINEARCH=win64 WINEDEBUG=-all
if [ -n "${MVC_WINEPREFIX:-}" ]; then WINEPREFIX=$MVC_WINEPREFIX
elif [ -f "$HOME/.local/share/video_cleanup-wine/drive_c/Python/python.exe" ]; then WINEPREFIX=$HOME/.local/share/video_cleanup-wine
else WINEPREFIX=$HOME/.local/share/mvc3d-wine; fi
export WINEPREFIX
PYDIR='C:\Python'
PYEXE="$WINEPREFIX/drive_c/Python/python.exe"
if [ ! -f "$PYEXE" ]; then
  echo "== first run: installing Windows Python $PYVER into $WINEPREFIX"
  CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/mvc3d
  INST="$CACHE/python-$PYVER-amd64.exe"
  mkdir -p "$CACHE"
  [ -f "$INST" ] || { curl -fL --progress-bar -o "$INST.part" "https://www.python.org/ftp/python/$PYVER/python-$PYVER-amd64.exe" && mv -f "$INST.part" "$INST"; }
  wine "$INST" /quiet InstallAllUsers=0 "TargetDir=$PYDIR" Include_launcher=0 Include_test=0 \
       Include_doc=0 Include_pip=1 Shortcuts=0 PrependPath=0 > /dev/null 2>&1 || true
  [ -f "$PYEXE" ] || { echo "installing Python under wine failed" >&2; exit 1; }
fi
wine "$PYDIR\\python.exe" -c "import PyInstaller" 2>/dev/null ||
  wine "$PYDIR\\python.exe" -m pip install --quiet --disable-pip-version-check --no-warn-script-location pyinstaller

echo "== building dist/3DMKVConverter.exe"
LOG=$(mktemp)
wine "$PYDIR\\python.exe" build.py > "$LOG" 2>&1 || { tail -15 "$LOG"; echo "build failed, full log: $LOG" >&2; exit 1; }
rm -f "$LOG"
[ -f dist/3DMKVConverter.exe ] || { echo "dist/3DMKVConverter.exe was not produced" >&2; exit 1; }
echo "dist/3DMKVConverter.exe  ($(du -h dist/3DMKVConverter.exe | cut -f1))"

if [ "${1:-}" = installer ]; then
  INNO_PREFIX=${INNO_PREFIX:-$HOME/.wine}
  ISCC=${ISCC:-$(ls -d "$INNO_PREFIX"/drive_c/Program\ Files/Inno\ Setup*/ISCC.exe "$INNO_PREFIX"/drive_c/Program\ Files\ \(x86\)/Inno\ Setup*/ISCC.exe 2>/dev/null | tail -1 || true)}
  [ -n "$ISCC" ] || { echo "Inno Setup not found under wine ($INNO_PREFIX); install it there or set ISCC and INNO_PREFIX" >&2; exit 1; }
  echo "== Inno Setup: $ISCC"
  VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' version.py)
  WINEPREFIX=$INNO_PREFIX wine "$ISCC" "/DMyAppVersion=$VERSION" packaging/win/mvc3d.iss 2>&1 | tail -4
  [ -f dist/installer/mvc3d_setup.exe ] || { echo "the installer was not produced" >&2; exit 1; }
  echo "dist/installer/mvc3d_setup.exe  ($(du -h dist/installer/mvc3d_setup.exe | cut -f1))"
fi
