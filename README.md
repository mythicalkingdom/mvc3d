# 3D MKV Converter

Turns a 3D Blu-ray MKV (AVC + MVC, as made by MakeMKV) into half/full SBS and/or TAB files, as MKV or MP4. A file that is already SBS or TAB can be repacked to the other layout (re-encodes; the window shows how much detail per eye survives).

    python3 mvc3d_gui.py [movie.mkv]          # window
    python3 mvc3d.py movie.mkv --sbs --tab    # command line (--help for options)

Needs: python3-tk, ffmpeg, mkvtoolnix, and the decoder in tools/edge264-mvc, a git submodule
(https://github.com/jens-duttke/edge264-mvc, BSD licence, pinned to the tested commit):

    git clone --recurse-submodules <this repo>      # or, in an existing clone: git submodule update --init
    make -C tools/edge264-mvc

Pipeline: mkvextract -> named pipe -> edge264mvc_test -O (both eyes side by side) -> ffmpeg (x264, SBS and TAB
from the same decode; audio, subtitles and chapters copied from the source). Nothing but the results is written to disk.
Settings are kept in ~/.video_3dmkv_gui.json.

## Debian package

    packaging/build_deb.sh        # builds mvc3d_<version>_amd64.deb here (version from version.py)
    sudo apt install ./mvc3d_0.1.0_amd64.deb

Installs `mvc3d-gui` (window, with menu entry and icon) and `mvc3d` (command line) under /usr/lib/mvc3d.
The edge264-mvc decoder is rebuilt from tools/edge264-mvc (git HEAD) for plain x86-64 with runtime
dispatch to AVX2/AVX-512, so the package does not depend on the CPU it was built on. Depends on
python3-tk, ffmpeg and mkvtoolnix.
