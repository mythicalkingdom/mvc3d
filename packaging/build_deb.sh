#!/bin/bash
# Build mvc3d_<version>_amd64.deb into the project folder.
#   packaging/build_deb.sh [version]
# The edge264-mvc decoder is built from the pristine source in tools/edge264-mvc (git HEAD) with a
# portable baseline (plain x86-64) plus v2/v3/v4 variants that it picks between at run time,
# so the package runs on any x86-64 CPU and is still fast on modern ones.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
VERSION="${1:-$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/version.py")}"
STAGE="$(mktemp -d)"
SRC="$(mktemp -d)"
trap 'rm -rf "$STAGE" "$SRC"' EXIT
LIB="$STAGE/usr/lib/mvc3d"

# --- the decoder
git -C "$ROOT/tools/edge264-mvc" archive HEAD | tar -x -C "$SRC"
make -C "$SRC" -j"$(nproc)" CFLAGS="-march=x86-64 -mtune=generic" VARIANTS=x86-64-v2,x86-64-v3,x86-64-v4 >/dev/null
strip --strip-unneeded "$SRC/edge264mvc_test" "$SRC/libedge264mvc.so.2"
install -d "$LIB/tools/edge264-mvc"      # where mvc3d.py looks for it; the binary finds its .so via $ORIGIN
install -m 755 "$SRC/edge264mvc_test"       "$LIB/tools/edge264-mvc/edge264mvc_test"
install -m 644 "$SRC/libedge264mvc.so.2"    "$LIB/tools/edge264-mvc/libedge264mvc.so.2"

# --- the program
install -d "$STAGE/DEBIAN" "$STAGE/usr/bin" "$STAGE/usr/share/doc/mvc3d" "$STAGE/usr/share/applications"
install -m 755 "$ROOT/mvc3d.py"      "$LIB/mvc3d.py"
install -m 755 "$ROOT/mvc3d_gui.py"  "$LIB/mvc3d_gui.py"
install -m 644 "$ROOT/tk_style.py"   "$LIB/tk_style.py"
install -m 644 "$ROOT/version.py"    "$LIB/version.py"
install -m 644 "$ROOT/mvc3d.png"     "$LIB/mvc3d.png"
install -m 755 "$HERE/mvc3d.wrapper"     "$STAGE/usr/bin/mvc3d"
install -m 755 "$HERE/mvc3d-gui.wrapper" "$STAGE/usr/bin/mvc3d-gui"
for n in 16 24 32 48 64 128 256; do
  install -d "$STAGE/usr/share/icons/hicolor/${n}x${n}/apps"
  install -m 644 "$ROOT/icons/mvc3d-$n.png" "$STAGE/usr/share/icons/hicolor/${n}x${n}/apps/mvc3d.png"
done
install -d "$STAGE/usr/share/icons/hicolor/scalable/apps"
install -m 644 "$ROOT/icons/mvc3d.svg" "$STAGE/usr/share/icons/hicolor/scalable/apps/mvc3d.svg"
install -m 644 "$HERE/mvc3d.desktop" "$STAGE/usr/share/applications/mvc3d.desktop"
install -m 644 "$ROOT/README.md"     "$STAGE/usr/share/doc/mvc3d/README.md"
install -m 644 "$SRC/LICENSE_BSD.txt" "$STAGE/usr/share/doc/mvc3d/LICENSE.edge264-mvc"

cat > "$STAGE/usr/share/doc/mvc3d/copyright" <<'C'
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: mvc3d

Files: *
Copyright: 2026 the mvc3d authors
License: GPL-3+

Files: usr/lib/mvc3d/tools/edge264-mvc/*
Copyright: 2013-2014 Celticom / TVLabs
           2014-2026 Thibault Raffaillac <traf@kth.se>
           2026 Jens Duttke
License: BSD-3-clause
Comment: edge264-mvc, https://github.com/jens-duttke/edge264-mvc, built from source for this package.
 The full licence text is in LICENSE.edge264-mvc in this directory.

License: GPL-3+
 This program is free software: you can redistribute it and/or modify it under the terms of
 the GNU General Public License as published by the Free Software Foundation, either version 3
 of the License, or (at your option) any later version.
 .
 This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
 without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
 See the GNU General Public License for more details.
 .
 On Debian systems, the full text of the GNU General Public License version 3 can be found in
 /usr/share/common-licenses/GPL-3.

License: BSD-3-clause
 Redistribution and use in source and binary forms, with or without modification, are permitted
 provided that the conditions in LICENSE.edge264-mvc are met.
C
printf 'mvc3d (%s) unstable; urgency=low\n\n  * Local build.\n\n -- Local build <noreply@localhost>  %s\n' "$VERSION" "$(date -R)" \
    | gzip -9n > "$STAGE/usr/share/doc/mvc3d/changelog.gz"
chmod -R u=rwX,go=rX "$STAGE"
SIZE=$(du -sk --exclude=DEBIAN "$STAGE" | cut -f1)
sed -e "s/@VERSION@/$VERSION/" -e "s/@SIZE@/$SIZE/" "$HERE/control.in" > "$STAGE/DEBIAN/control"

OUT="$ROOT/mvc3d_${VERSION}_amd64.deb"
fakeroot dpkg-deb --root-owner-group --build "$STAGE" "$OUT" >/dev/null
echo "built $OUT ($(du -h "$OUT" | cut -f1))"
