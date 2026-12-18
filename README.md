# 3D MKV Converter

Turns a **3D Blu-ray MKV** (the kind MakeMKV makes: an AVC video with the second eye stored as MVC)
into ordinary **side-by-side (SBS)** and/or **top-and-bottom (TAB)** files that any 3D TV, projector
or VR player can show. A much simpler, Linux-native (and Windows) replacement for the BD3D2MK3D workflow.

![The main window after converting a 3D MKV](docs/screenshot-mvc.png)

(The movie name above is made up.)

## What it does

- Decodes **both eyes** of the MVC stream and writes **SBS and TAB from one decode**.
- **Half or full** resolution (half = what most 3D TVs expect; full = 3840x1080 SBS / 1920x2160 TAB).
- Output as **MKV** (keeps every audio track, the PGS subtitles and the chapters) or **MP4**
  (DTS/TrueHD audio is converted to AC3 or AAC; picture subtitles cannot be kept).
- Reads which eye is the base view from the file, and lets you override it.
- Tags the result so players know the layout: Matroska stereo-mode for MKV, the x264 frame-packing
  message for both.
- Optional NVENC encoding on an NVIDIA card (off by default): several times faster; quality is set by CRF + 4.
  NVENC cannot write the frame-packing tag into the video, so MKV files keep their stereo-mode flag but MP4
  files carry no 3D flag.
- Pick the audio and subtitle tracks to keep; test on just the first few minutes; stop at any time.
- Refuses files that are not 3D Blu-ray MKVs, and can **repack** a file that is already SBS or TAB
  into the other layout:

![Repacking an SBS/TAB file](docs/screenshot-repack.png)

Repacking re-encodes the picture, and a *half* SBS or TAB file has already thrown away half of the
detail of each eye, so the window tells you what survives (a half-TAB converted to half-SBS keeps about
960x540 per eye). Converting from a *full* SBS/TAB, or from the original 3D MKV, loses nothing extra.
Start from the original 3D MKV whenever you can.

## Install

### Windows

Download `mvc3d_setup.exe` from the [Releases](https://github.com/mythicalkingdom/mvc3d/releases) page and
run it. The decoder is included; ffmpeg and MKVToolNix are not. If they are missing, the program says so
when it starts. Install them from a Command Prompt or PowerShell with winget:

    winget install Gyan.FFmpeg
    winget install MoritzBunkus.MKVToolNix

and start the program again. (Or download them from ffmpeg.org and mkvtoolnix.download.)

The Windows build is made and tested under Wine on Linux; it has not been run on a real Windows machine yet,
so please report anything odd.

### Debian / Ubuntu

Download the `.deb` from the [Releases](https://github.com/mythicalkingdom/mvc3d/releases) page and install it:

    sudo apt install ./mvc3d_<version>_amd64.deb

It adds **3D MKV Converter** to the menu and two commands: `mvc3d-gui` (window) and `mvc3d`
(command line). It needs `python3-tk`, `ffmpeg` and `mkvtoolnix`, which apt installs for you; the decoder
is included.

### Running from a checkout

    git clone --recurse-submodules https://github.com/mythicalkingdom/mvc3d      # or: git submodule update --init
    make -C tools/edge264-mvc                             # the decoder, a submodule (see Credits)
    python3 mvc3d_gui.py [movie.mkv]                      # window
    python3 mvc3d.py movie.mkv --sbs --tab                # command line, --help lists the options

Settings are remembered in `~/.video_3dmkv_gui.json`.

### Building the Windows installer

On Linux, with `wine`, `gcc-mingw-w64-x86-64`, a Windows Python with PyInstaller in a wine prefix and
Inno Setup (see the header of the script):

    packaging/win/build-win.sh installer      # writes dist/installer/mvc3d_setup.exe

The release workflow builds it on a Windows runner as well.

### Building the .deb

    packaging/build_deb.sh        # writes mvc3d_<version>_amd64.deb here (version in version.py)

Releases are built automatically: bump `version.py`, commit, then

    git tag v<version> && git push origin v<version>

and the GitHub workflow (`.github/workflows/release.yml`) builds the `.deb` and the Windows installer and
attaches both to a new release. Pushes to `main` also build them, as downloadable workflow artifacts,
without making a release.

The decoder is built from the pinned submodule commit for plain x86-64 with run-time dispatch to
AVX2/AVX-512, so the package does not depend on the CPU it was built on.

## How it works

    ffmpeg (copy) --pipe--> edge264mvc_test -O --y4m--> ffmpeg (x264) --> SBS file
                                                                      \-> TAB file
                  mkvmerge then adds the source's audio, subtitles and chapters (MKV output)

Nothing but the results (and, for MKV, a temporary video-only copy of each) is written to disk. Speed is mostly x264: both layouts together run at roughly
0.6-0.7x real time at the `medium` preset on a 12-core machine (the decoder itself does ~240 fps), so a
feature film takes a couple of hours. A faster preset or a single layout cuts that.

## Credits and licence

This program is free software under the **GNU General Public License, version 3 or later**; see
[LICENSE](LICENSE).

- [edge264-mvc](https://github.com/jens-duttke/edge264-mvc) by Jens Duttke, derived from
  [edge264](https://github.com/tvlabs/edge264) by Thibault Raffaillac: the MVC decoder, included as a
  git submodule and bundled in the .deb and the Windows installer. BSD 3-clause licence (compatible with the GPL); its notice
  is installed as `LICENSE.edge264-mvc`.
- [FFmpeg](https://ffmpeg.org), [x264](https://www.videolan.org/developers/x264.html) and
  [MKVToolNix](https://mkvtoolnix.download) do the rest; they are run as separate programs.
- Inspired by BD3D2MK3D by r0lZ, which wraps AviSynth, FRIMSource and x264 on Windows.
