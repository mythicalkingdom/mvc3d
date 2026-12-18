#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Convert a 3D Blu-ray (MVC) MKV, as made by MakeMKV, into half/full SBS and/or TAB files.

Pipeline (nothing is written to disk except the results):

    ffmpeg (copy to Annex B)  --pipe-->  edge264mvc_test -O  --y4m-->  ffmpeg (x264, one or two outputs)

    mkvmerge then adds the source's audio, subtitles and chapters to each (MKV output).

edge264mvc_test (https://github.com/jens-duttke/edge264-mvc) decodes both eyes of the AVC+MVC
stream and writes them side by side (base view | dependent view). ffmpeg cuts the two eyes
apart again, squeezes/stacks them and encodes. SBS and TAB are produced from the same decode.

Command line:  mvc3d.py movie.mkv --sbs --tab [--full] [--mp4] [--crf 20] [--minutes 2]
"""
import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import json
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIN = os.name == "nt"
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else HERE
EXE = ".exe" if WIN else ""
_NO_CONSOLE = 0x08000000            # Windows: CREATE_NO_WINDOW (no console flashing up per tool)
MODES = {"sbs": ("SBS", 3, 1), "tab": ("TAB", 4, 3)}    # key -> (label, x264 frame-packing, mkv stereo-mode)
STD_FPS = [(24000, 1001), (24, 1), (25, 1), (30000, 1001), (30, 1), (50, 1), (60000, 1001), (60, 1)]
MP4_AUDIO_OK = {"A_AC3", "A_EAC3", "A_AAC", "A_MPEG/L3"}
MP4_TEXT_SUBS = {"S_TEXT/UTF8", "S_TEXT/ASCII"}
PRESETS = ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower"]


class ConvertError(Exception):
    pass


class Cancelled(Exception):
    pass


# --- tools -------------------------------------------------------------------------------
def _extra_dirs():
    """Windows: where winget / the installers put ffmpeg and MKVToolNix (PATH is only refreshed
    for programs started after an install, so look there too)."""
    if not WIN:
        return []
    dirs = [APP_DIR, APP_DIR / "ffmpeg" / "bin", APP_DIR / "mkvtoolnix"]
    for v in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        if os.environ.get(v):
            dirs.append(Path(os.environ[v]) / "MKVToolNix")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        wg = Path(local) / "Microsoft" / "WinGet"
        dirs.append(wg / "Links")
        dirs += sorted((wg / "Packages").glob("Gyan.FFmpeg*/ffmpeg-*/bin"))
    return dirs


def find_tool(name):
    """Path of an external tool: an env override, our own build under tools/, or on PATH
    (on Windows also the usual install folders)."""
    env = os.environ.get("MVC3D_" + name.upper().replace("-", "_"))
    candidates = [env] if env else []
    if name == "edge264mvc_test":
        for base in dict.fromkeys((APP_DIR, HERE)):
            candidates.append(str(base / "tools" / "edge264-mvc" / (name + EXE)))
    candidates.append(shutil.which(name))
    candidates += [str(d / (name + EXE)) for d in _extra_dirs()]
    for c in candidates:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def install_help(missing):
    """Short text on how to get the missing programs (shown in the window and on the command line)."""
    lines = []
    need_ff = "ffmpeg" in missing
    need_mkv = any(m in missing for m in ("mkvmerge",))
    if WIN:
        lines.append("Open a Command Prompt or PowerShell and run:")
        if need_ff:
            lines.append("    winget install Gyan.FFmpeg")
        if need_mkv:
            lines.append("    winget install MoritzBunkus.MKVToolNix")
        lines.append("(or download them from ffmpeg.org and mkvtoolnix.download), then restart this program.")
    else:
        pkgs = [p for p, n in (("ffmpeg", need_ff), ("mkvtoolnix", need_mkv)) if n]
        if pkgs:
            lines.append("Install them, e.g.: sudo apt install " + " ".join(pkgs))
    if "edge264mvc_test" in missing:
        lines.append("The decoder (edge264mvc_test) is missing: reinstall the program"
                     if WIN or HERE == Path("/usr/lib/mvc3d") else
                     "Build the decoder: git submodule update --init && make -C tools/edge264-mvc")
    return "\n".join(lines)


def _popen(cmd, **kw):
    """Popen in its own process group / without a console window; stdin defaults to nothing
    (a windowed Windows program has no valid stdin to hand on)."""
    kw.setdefault("stdin", subprocess.DEVNULL)
    if WIN:
        kw["creationflags"] = kw.get("creationflags", 0) | _NO_CONSOLE
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(cmd, **kw)


def _run(cmd, **kw):
    kw.setdefault("stdin", subprocess.DEVNULL)
    if WIN:
        kw["creationflags"] = kw.get("creationflags", 0) | _NO_CONSOLE
    return subprocess.run(cmd, **kw)


def _kill(p):
    if p.poll() is None:
        try:
            if WIN:
                p.kill()
            else:
                os.killpg(p.pid, signal.SIGTERM)
        except OSError:
            pass


def _extract_cmd(ffmpeg, info):
    """ffmpeg command that writes the video track as one raw Annex B stream (AVC and MVC parts
    together) to stdout.  The decoder gives identical pictures from it as from mkvextract's output,
    and it needs no named pipe, so it works the same on Linux and Windows."""
    return [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-i", str(info.path),
            "-map", f"0:{info.video_id}", "-c", "copy", "-bsf:v", "h264_mp4toannexb", "-f", "h264", "-"]


def check_tools():
    """Return (paths dict, list of missing tool names)."""
    paths = {n: find_tool(n) for n in ("edge264mvc_test", "ffmpeg", "mkvmerge")}
    return paths, [n for n, p in paths.items() if not p]


# --- probing -----------------------------------------------------------------------------
@dataclass
class Track:
    index: int              # mkvmerge id == ffmpeg stream index
    kind: str               # "audio" | "subtitles"
    codec: str
    codec_id: str
    lang: str = ""
    name: str = ""
    channels: int = 0
    default: bool = False

    def describe(self):
        bits = [self.codec]
        if self.channels:
            bits.append({1: "mono", 2: "stereo", 6: "5.1", 8: "7.1"}.get(self.channels, f"{self.channels} ch"))
        if self.lang:
            bits.append(self.lang)
        if self.name:
            bits.append(f"\u201c{self.name}\u201d")
        return " \u00b7 ".join(bits)


STEREO_NAMES = {1: "side-by-side", 2: "top-bottom", 3: "top-bottom", 4: "checkerboard", 5: "checkerboard",
                6: "row-interleaved", 7: "row-interleaved", 8: "column-interleaved", 9: "column-interleaved",
                10: "anaglyph", 11: "side-by-side", 12: "anaglyph"}
# NAL unit types of the MVC second view: 15 = subset SPS, 20 = coded slice extension
_MVC_NAL = re.compile(b"\\x00\\x00\\x01[" + bytes(b for b in range(256) if b & 0x1f in (15, 20)).replace(b"\\", b"\\\\").replace(b"]", b"\\]").replace(b"^", b"\\^").replace(b"-", b"\\-") + b"]", re.S)


@dataclass
class Info:
    path: Path
    width: int = 0
    height: int = 0
    fps: tuple = (24000, 1001)
    duration: float = 0.0           # seconds
    video_id: int = 0
    stereo_mode: int = None         # Matroska stereo-mode of the video track (13 left base, 14 right base)
    base_view: str = None           # "left" / "right" / None (undetected: ask the user)
    writing_app: str = ""
    title: str = ""                 # Matroska segment title
    has_mvc: bool = None            # True if the stream carries the second (MVC) view
    layout: str = None              # packed (non-MVC) 3D files: "sbs" / "tab" / None = not recognised
    layout_from: str = ""           # how the layout was found (shown to the user)
    right_first: bool = False       # packed files: right eye comes first
    audio: list = field(default_factory=list)
    subs: list = field(default_factory=list)

    @property
    def fps_float(self):
        return self.fps[0] / self.fps[1]


def probe(path):
    """Read the track list from the MKV with mkvmerge -J."""
    mkvmerge = find_tool("mkvmerge")
    if not mkvmerge:
        raise ConvertError("mkvmerge not found\n" + install_help(["mkvmerge"]))
    r = _run([mkvmerge, "-J", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode not in (0, 1):
        raise ConvertError("mkvmerge could not read the file:\n" + (r.stdout + r.stderr).strip()[-500:])
    try:
        j = json.loads(r.stdout)
    except ValueError:
        raise ConvertError("mkvmerge could not read the file (is it a Matroska file?)")
    info = Info(path=Path(path))
    info.duration = j.get("container", {}).get("properties", {}).get("duration", 0) / 1e9
    info.title = j.get("container", {}).get("properties", {}).get("title", "") or ""
    for t in j.get("tracks", []):
        p = t.get("properties", {})
        if t["type"] == "video" and not info.width:
            m = re.match(r"(\d+)x(\d+)", p.get("pixel_dimensions", ""))
            if m:
                info.width, info.height = int(m[1]), int(m[2])
            info.video_id = t["id"]
            info.writing_app = p.get("tag__statistics_writing_app", "")
            dd = p.get("default_duration")
            if dd:
                fps = 1e9 / dd
                info.fps = min(STD_FPS, key=lambda f: abs(f[0] / f[1] - fps))
            info.stereo_mode = p.get("stereo_mode")
            info.base_view = {13: "left", 14: "right"}.get(info.stereo_mode)
        elif t["type"] in ("audio", "subtitles"):
            tr = Track(t["id"], t["type"], t["codec"], p.get("codec_id", ""), p.get("language", ""),
                       p.get("track_name", ""), p.get("audio_channels", 0), bool(p.get("default_track")))
            (info.audio if t["type"] == "audio" else info.subs).append(tr)
    if not info.width:
        raise ConvertError("The file has no video track")
    info.has_mvc = has_mvc(info)
    if not info.has_mvc:
        detect_layout(info)
    return info


def detect_layout(info):
    """Find out whether a non-MVC file is a packed SBS/TAB file: from its stereo-mode flag,
    then from its file name, then from the shape of the picture."""
    sm = info.stereo_mode
    if sm in (1, 11):
        info.layout, info.right_first, info.layout_from = "sbs", sm == 11, "stereo-mode flag"
    elif sm in (2, 3):
        info.layout, info.right_first, info.layout_from = "tab", sm == 2, "stereo-mode flag"
    else:
        m = re.search(r"(?<![A-Za-z])(?:H|F|HALF|FULL)?[ ._-]?(SBS|TAB)(?![A-Za-z])", info.path.stem, re.I)
        ar = info.width / info.height
        if m:
            info.layout, info.layout_from = m[1].lower(), "file name"
        elif ar > 2.7:
            info.layout, info.layout_from = "sbs", "picture shape"
        elif ar < 1.2:
            info.layout, info.layout_from = "tab", "picture shape"


def reference_eye(layout, W, H):
    """(width, height, is_full) of one eye at full size, for a packed W x H frame. A half-SBS/TAB
    frame holds eyes squeezed to half; the 'reference' is what they would be unsqueezed."""
    if layout == "sbs":
        return (W // 2, H, True) if W / H > 2.7 else (W, H, False)
    return (W, H // 2, True) if W / H < 1.2 else (W, H, False)


def conversion_note(info, opts, mode):
    """One-line description of what converting a packed file to `mode` does to the detail per eye."""
    layout = opts.src_layout or info.layout
    RW, RH, is_full = reference_eye(layout, info.width, info.height)
    sw, sh = (info.width // 2, info.height) if layout == "sbs" else (info.width, info.height // 2)
    tw, th = _target_eye(mode, RW, RH, opts.full)
    ew, eh = min(sw, tw), min(sh, th)
    native = (RW // 2, RH) if mode == "sbs" else (RW, RH // 2)
    note = f"{MODES[mode][0]}: each eye keeps about {ew}x{eh} of detail"
    if opts.full:
        return note
    if (ew, eh) == native:
        return note + " (same as a native half file)"
    return note + f" (a native half {MODES[mode][0]} has {native[0]}x{native[1]})"


def has_mvc(info, scan_bytes=8 << 20):
    """Look for MVC NAL units (types 15/20) in the first few MB of the video stream.
    Only a 3D Blu-ray MKV has them; ordinary 2D and already-packed SBS/TAB files do not."""
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        return None
    p = _popen(_extract_cmd(ffmpeg, info), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    found, seen, tail = False, 0, b""
    try:
        while seen < scan_bytes and not found:
            chunk = p.stdout.read(1 << 20)
            if not chunk:
                break
            found = bool(_MVC_NAL.search(tail + chunk))
            tail = chunk[-4:]
            seen += len(chunk)
    finally:
        _kill(p)
        p.stdout.close()
        p.wait()
    return found


def not_3d_reason(info):
    """Why the file cannot be converted (None if it can)."""
    if info.has_mvc is not False:
        return None
    name = STEREO_NAMES.get(info.stereo_mode)
    if name:
        return (f"This file is already 3D ({name}, according to its stereo-mode flag). "
                "It has no separate second view to convert.")
    return ("This file has no second (MVC) view, so it is an ordinary 2D video or an already-packed 3D file. "
            "Only 3D Blu-ray MKVs (AVC + MVC, as made by MakeMKV) can be converted.")


# --- options -----------------------------------------------------------------------------
@dataclass
class Options:
    outputs: tuple = ("sbs", "tab")
    full: bool = False              # full-resolution SBS (3840x1080) / TAB (1920x2160)
    container: str = "mkv"          # "mkv" | "mp4"
    crf: int = 20
    preset: str = "medium"
    nvenc: bool = False             # encode on the NVIDIA card instead of x264 (faster, no frame-packing tag in the stream)
    base_view: str = "left"         # MVC source: which eye is in the AVC (base) stream
    src_layout: str = ""            # packed source: "sbs" / "tab" (default: detected)
    right_first: bool = None        # packed source: right eye first (default: detected)
    audio: tuple = ()               # track ids to keep
    subs: tuple = ()
    audio_convert: str = "ac3"      # mp4 only: codec for audio that mp4 can't hold ("ac3" | "aac")
    minutes: float = 0              # >0: only convert the first N minutes (a quick test)
    outdir: str = ""
    overwrite: bool = False


def clean_stem(path):
    """Movie name without the '[3D MVC]'-style tag."""
    stem = Path(path).stem
    stem = re.sub(r"\s*[\[\(]\s*3D[ _-]*(MVC|BD|MKV)?\s*[\]\)]", "", stem, flags=re.I)
    stem = re.sub(r"[\s._-]+3D[ _-]*MVC\b", "", stem, flags=re.I)
    stem = re.sub(r"\s*[\[\(]\s*3D[ _.-]*(?:H|F)?[ _.-]?(?:SBS|TAB)\s*[\]\)]", "", stem, flags=re.I)
    stem = re.sub(r"[\s._-]+(?:3D[ _.-]*)?(?:H|F|HALF|FULL)?[ ._-]?(?:SBS|TAB)\b", "", stem, flags=re.I)
    return stem.strip(" ._-") or Path(path).stem


def output_path(info, opts, mode):
    label = MODES[mode][0]
    outdir = Path(opts.outdir) if opts.outdir else info.path.parent
    return outdir / f"{clean_stem(info.path)} [3D {label}].{opts.container}"


# --- running -----------------------------------------------------------------------------
def _even(n):
    return int(n) - int(n) % 2


def _target_eye(mode, RW, RH, full):
    """Size of one eye inside the output frame."""
    if full:
        return RW, RH
    return (_even(RW // 2), RH) if mode == "sbs" else (RW, _even(RH // 2))


def _source_eyes(info, opts):
    """(pipe, left_rect, right_rect, RW, RH, is_full): where the eyes are in the frame ffmpeg receives
    (rect = w, h, x, y)."""
    W, H = info.width, info.height
    if info.has_mvc:        # decoded frame = base view | dependent view
        l, r = (0, W) if opts.base_view == "left" else (W, 0)
        return True, (W, H, l, 0), (W, H, r, 0), W, H, True
    layout = opts.src_layout or info.layout
    rf = info.right_first if opts.right_first is None else opts.right_first
    RW, RH, is_full = reference_eye(layout, W, H)
    if layout == "sbs":
        a, b = (W // 2, H, 0, 0), (W // 2, H, W // 2, 0)
    else:
        a, b = (W, H // 2, 0, 0), (W, H // 2, 0, H // 2)
    return False, (a, b)[rf], (b, a)[rf], RW, RH, is_full


def _eye_filters(info, opts, tags):
    """filter_complex text and {mode: label}: cut the left/right eyes out of the source frame
    and pack them for each wanted mode."""
    _, lr, rr, RW, RH, _ = _source_eyes(info, opts)
    n = len(tags)
    parts = [f"[0:v:0]split={2 * n}" + "".join(f"[e{i}]" for i in range(2 * n))]
    labels = {}
    for k, mode in enumerate(tags):
        tw, th = _target_eye(mode, RW, RH, opts.full)
        for side, rect in (("l", lr), ("r", rr)):
            w, h, x, y = rect
            sc = "" if (w, h) == (tw, th) else f",scale={tw}:{th}:flags=lanczos"
            src = f"e{2 * k + (side == 'r')}"
            parts.append(f"[{src}]crop={w}:{h}:{x}:{y}{sc}[{side}{k}]")
        parts.append(f"[l{k}][r{k}]{'hstack' if mode == 'sbs' else 'vstack'},setsar=1,format=yuv420p[o{k}]")
        labels[mode] = f"o{k}"
    return ";".join(parts), labels


_NVENC = {}


def nvenc_available():
    """True if ffmpeg can open an NVENC H.264 encoder on this machine."""
    if "ok" not in _NVENC:
        ffmpeg = find_tool("ffmpeg")
        ok = False
        if ffmpeg:
            r = _run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=black:s=256x144",
                                "-frames:v", "1", "-c:v", "h264_nvenc", "-f", "null", "-"],
                               capture_output=True)
            ok = r.returncode == 0
        _NVENC["ok"] = ok
    return _NVENC["ok"]


def _video_args(opts, fp):
    """Encoder options: x264 (writes the frame-packing tag) or NVENC (several times faster)."""
    if opts.nvenc:
        # cq = CRF + 4 gave about the same size and PSNR as x264 medium in a test
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr",
                "-cq", str(min(51, opts.crf + 4)), "-b:v", "0", "-spatial-aq", "1",
                "-temporal-aq", "1", "-rc-lookahead", "32", "-forced-idr", "1"]
    return ["-c:v", "libx264", "-preset", opts.preset, "-crf", str(opts.crf),
            "-x264-params", f"frame-packing={fp}"]


def _stream_args(info, opts, src):
    """-map/-c options for one output file."""
    a = []
    mp4 = opts.container == "mp4"
    by_id = {t.index: t for t in info.audio + info.subs}
    for i, tid in enumerate(opts.audio):
        t = by_id[tid]
        a += ["-map", f"{src}:{tid}"]
        if mp4 and t.codec_id not in MP4_AUDIO_OK:
            ch = min(t.channels or 2, 6)
            if opts.audio_convert == "aac":
                a += [f"-c:a:{i}", "aac", f"-b:a:{i}", f"{64 * ch + 64}k", f"-ac:a:{i}", str(ch)]
            else:
                a += [f"-c:a:{i}", "ac3", f"-b:a:{i}", "640k" if ch > 2 else "192k", f"-ac:a:{i}", str(ch)]
        else:
            a += [f"-c:a:{i}", "copy"]
    for i, tid in enumerate(opts.subs):
        t = by_id[tid]
        a += ["-map", f"{src}:{tid}"]
        a += [f"-c:s:{i}", ("mov_text" if t.codec_id in MP4_TEXT_SUBS else "copy") if mp4 else "copy"]
    return a


def subs_usable(info, container):
    """Subtitle tracks that fit the container (mp4 takes only text subs)."""
    if container == "mkv":
        return list(info.subs)
    return [t for t in info.subs if t.codec_id in MP4_TEXT_SUBS]


class _Proc:
    """A subprocess in its own process group with its output drained in a thread."""

    def __init__(self, cmd, **kw):
        self.cmd = cmd
        self.tail = []
        self.p = _popen(cmd, **kw)

    def drain(self, stream, handler=None):
        def run():
            for raw in iter(lambda: stream.readline(), b""):
                line = raw.decode("utf-8", "replace").rstrip()
                if handler:
                    handler(line)
                elif line:
                    self.tail.append(line)
                    del self.tail[:-30]
        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t

    def kill(self):
        _kill(self.p)


def check_job(info, opts):
    """Validate the request; returns the list of modes to make (raises ConvertError)."""
    if info.has_mvc:
        if opts.base_view not in ("left", "right"):
            raise ConvertError("Choose which eye is in the AVC stream")
        return list(opts.outputs)
    layout = opts.src_layout or info.layout
    if layout not in ("sbs", "tab"):
        raise ConvertError("This file has no second (MVC) view and is not recognised as SBS or TAB. "
                           "If it is a packed 3D file, say which layout it has.")
    _, _, _, RW, RH, is_full = _source_eyes(info, opts)[:6]
    if opts.full and not is_full:
        raise ConvertError("The source is a half-resolution file: a full-resolution output would only enlarge it.")
    modes = [m for m in opts.outputs if m != layout or (is_full and not opts.full)]
    if not modes:
        raise ConvertError(f"The file is already {layout.upper()}; choose the other layout"
                           + (" or half resolution." if is_full else "."))
    return modes


def _remove(*groups):
    for g in groups:
        for p in g.values():
            try:
                p.unlink()
            except OSError:
                pass


def _mux_mkv(mkvmerge, info, opts, mode, video, out, log, cancel):
    """Join the encoded video with the source's audio, subtitles and chapters."""
    log(f"Joining audio, subtitles and chapters into the {mode.upper()} file")
    cmd = [mkvmerge, "-q", "-o", str(out)]
    if opts.minutes:        # test clip: cut audio, subtitles and chapters to the encoded length
        cmd += ["--split", f"parts:00:00:00.000-{int(opts.minutes * 60) // 3600:02d}:"
                           f"{int(opts.minutes * 60) // 60 % 60:02d}:{int(opts.minutes * 60) % 60:02d}.000"]
    if info.title:
        cmd += ["--title", info.title]
    # tell players which 3D layout this is: Matroska stereo-mode 1 = SBS (left first), 3 = TAB (left first)
    cmd += ["--stereo-mode", f"0:{MODES[mode][2]}", str(video), "--no-video"]
    cmd += ["--audio-tracks", ",".join(map(str, opts.audio))] if opts.audio else ["--no-audio"]
    cmd += ["--subtitle-tracks", ",".join(map(str, opts.subs))] if opts.subs else ["--no-subtitles"]
    cmd += [str(info.path)]
    pr = _Proc(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    pr.drain(pr.p.stdout)
    while pr.p.poll() is None:
        if cancel is not None and cancel.is_set():
            pr.kill()
            raise Cancelled()
        time.sleep(0.2)
    time.sleep(0.2)
    if opts.minutes:        # mkvmerge names the piece <name>-001.<ext>
        piece = out.with_name(out.stem + "-001" + out.suffix)
        if piece.exists():
            os.replace(piece, out)
    if pr.p.returncode not in (0, 1) or not out.exists():
        raise ConvertError("mkvmerge failed:\n" + "\n".join(pr.tail[-8:]))


def convert(info, opts, log=print, progress=lambda f, text="": None, cancel=None):
    """Run the conversion. Returns the list of finished output paths.
    cancel is a threading.Event. Raises ConvertError / Cancelled."""
    tools, missing = check_tools()
    if info.has_mvc is False:       # packed source: no decoder needed
        missing = [m for m in missing if m != "edge264mvc_test"]
    if missing:
        raise ConvertError("Missing tools: " + ", ".join(missing) + "\n" + install_help(missing))
    if not opts.outputs:
        raise ConvertError("Nothing to do: tick SBS and/or TAB")
    if opts.nvenc and not nvenc_available():
        raise ConvertError("No NVENC encoder available (needs an NVIDIA card and driver). Untick the graphics card option.")
    tags = check_job(info, opts)
    if opts.nvenc and opts.container == "mp4":
        log("Note: NVENC cannot write the 3D frame-packing tag, so these MP4 files carry no 3D flag "
            "in the video (players that need it will not detect 3D).")
    finals = {m: output_path(info, opts, m) for m in tags}
    for p in finals.values():
        if p.resolve() == info.path.resolve():
            raise ConvertError(f"The output would overwrite the source file: {p}")
        if p.exists() and not opts.overwrite:
            raise ConvertError(f"Already exists: {p}")
        p.parent.mkdir(parents=True, exist_ok=True)
    parts = {m: p.with_name(p.name + ".part") for m, p in finals.items()}
    # MKV: ffmpeg encodes only the video; mkvmerge then adds the source's audio, subtitles and
    # chapters.  (ffmpeg alone stores each audio track as one block ahead of the video, which
    # VLC copes with but GStreamer players such as Totem do not.)
    mkv = opts.container == "mkv"
    vparts = {m: p.with_name(p.name + ".video") for m, p in parts.items()}

    total = info.duration
    if opts.minutes and opts.minutes * 60 < total:
        total = opts.minutes * 60
    fc, labels = _eye_filters(info, opts, tags)
    pipe = bool(info.has_mvc)
    src = 1 if pipe else 0              # ffmpeg input number of the source MKV (audio, subtitles, chapters)

    ff = [tools["ffmpeg"], "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
          "-progress", "pipe:1", "-nostats"]
    if pipe:
        ff += ["-f", "yuv4mpegpipe", "-i", "-"] + ([] if mkv else ["-i", str(info.path)])
    else:
        ff += ["-i", str(info.path)]
    ff += ["-filter_complex", fc]
    for mode in tags:
        fp = MODES[mode][1]
        if mkv:
            ff += ["-map", f"[{labels[mode]}]", "-map_chapters", "-1", "-map_metadata", "-1",
                   *_video_args(opts, fp)]
        else:
            ff += ["-map", f"[{labels[mode]}]", *_stream_args(info, opts, src),
                   "-map_chapters", str(src), "-map_metadata", str(src),
                   *_video_args(opts, fp)]
        if pipe:        # the decoder's raw frames carry no colour tags
            ff += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                   "-color_range", "tv"]
        if opts.container == "mp4":
            ff += ["-movflags", "+faststart"]
        if opts.minutes and mkv:    # one second extra with a keyframe at the cut, where mkvmerge splits
            ff += ["-t", f"{opts.minutes * 60 + 1:.3f}", "-force_key_frames", f"expr:gte(t,{opts.minutes * 60:.3f})"]
        elif opts.minutes:
            ff += ["-t", f"{opts.minutes * 60:.3f}"]
        ff += ["-f", "matroska" if mkv else "mp4", str(vparts[mode] if mkv else parts[mode])]

    procs = []
    ex = dec = None
    state = {"out": 0.0, "speed": ""}
    try:
        if pipe:
            log("Decoding both eyes: ffmpeg \u2192 edge264-mvc \u2192 ffmpeg")
            ex = _Proc(_extract_cmd(tools["ffmpeg"], info), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            procs.append(ex)
            ex.drain(ex.p.stderr)
            dec = _Proc([tools["edge264mvc_test"], "-", "-O"], stdin=ex.p.stdout,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            ex.p.stdout.close()             # the decoder owns the read end now
            procs.append(dec)
            dec.drain(dec.p.stderr)
            enc = _Proc(ff, stdin=dec.p.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            dec.p.stdout.close()            # ffmpeg owns the read end now
        else:
            layout = opts.src_layout or info.layout
            log(f"Repacking {layout.upper()} \u2192 " + " + ".join(m.upper() for m in tags))
            for m in tags:
                log("  " + conversion_note(info, opts, m))
            enc = _Proc(ff, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        procs.append(enc)

        def on_progress(line):
            k, _, v = line.partition("=")
            if k == "out_time_us" and v.strip().isdigit():
                state["out"] = int(v) / 1e6
                if total > 0:
                    progress(min(state["out"] / total, 1.0), state["speed"])
            elif k == "speed":
                state["speed"] = v.strip()
        enc.drain(enc.p.stdout, on_progress)
        enc.drain(enc.p.stderr)

        started = time.time()
        while enc.p.poll() is None:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            for pr, name in ((ex, "ffmpeg (reading the source)"), (dec, "edge264mvc")):
                rc = pr.p.poll() if pr else None
                if rc not in (None, 0) and not opts.minutes:
                    raise ConvertError(f"{name} failed (exit {rc}):\n" + "\n".join(pr.tail[-8:]))
            time.sleep(0.2)
        time.sleep(0.3)
        if enc.p.returncode != 0:
            raise ConvertError("ffmpeg failed:\n" + "\n".join(enc.tail[-10:]))
        if pipe and not opts.minutes:
            for pr, name in ((dec, "edge264mvc"), (ex, "ffmpeg (reading the source)")):
                try:
                    rc = pr.p.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    rc = -1
                if rc != 0:
                    raise ConvertError(f"{name} failed (exit {rc}):\n" + "\n".join(pr.tail[-8:]))
        log(f"Encoded {state['out'] / 60:.1f} min of video in {(time.time() - started) / 60:.1f} min")
    except BaseException:
        for pr in procs:
            pr.kill()
        _remove(parts, vparts)
        raise
    finally:
        for pr in procs:
            pr.kill()

    done = []
    for mode in tags:
        if mkv:
            try:
                _mux_mkv(tools["mkvmerge"], info, opts, mode, vparts[mode], parts[mode], log, cancel)
            except BaseException:
                _remove(parts, vparts)
                raise
            vparts[mode].unlink()
        os.replace(parts[mode], finals[mode])
        done.append(finals[mode])
        log(f"Wrote {finals[mode]}")
    progress(1.0, "")
    return done


def default_options(info):
    """Sensible starting options for a probed file."""
    o = Options(base_view=info.base_view or "left")
    o.audio = tuple(t.index for t in info.audio)
    o.subs = tuple(t.index for t in info.subs)
    return o


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):      # a Windows console cannot show arrows etc.: never crash on that
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    try:
        from version import __version__
    except ImportError:
        __version__ = "dev"
    ap.add_argument("--version", action="version", version=f"mvc3d {__version__}")
    ap.add_argument("mkv")
    ap.add_argument("--sbs", action="store_true")
    ap.add_argument("--tab", action="store_true")
    ap.add_argument("--full", action="store_true", help="full-resolution (3840x1080 / 1920x2160)")
    ap.add_argument("--mp4", action="store_true")
    ap.add_argument("--crf", type=int, default=20)
    ap.add_argument("--preset", default="medium", choices=PRESETS)
    ap.add_argument("--nvenc", action="store_true",
                    help="encode on the NVIDIA card (several times faster; MP4 gets no frame-packing tag)")
    ap.add_argument("--base", choices=("left", "right"), help="eye in the AVC stream (default: from the file)")
    ap.add_argument("--from-layout", choices=("sbs", "tab"), help="source is a packed file with this layout (default: detected)")
    ap.add_argument("--right-first", action="store_true", help="packed source: right eye first")
    ap.add_argument("--audio-convert", choices=("ac3", "aac"), default="ac3")
    ap.add_argument("--minutes", type=float, default=0, help="only the first N minutes (test)")
    ap.add_argument("-o", "--outdir", default="")
    ap.add_argument("--overwrite", action="store_true")
    a = ap.parse_args(argv)
    info = probe(a.mkv)
    opts = default_options(info)
    opts.outputs = tuple(m for m in ("sbs", "tab") if getattr(a, m)) or ("sbs", "tab")
    opts.full, opts.container, opts.crf, opts.preset = a.full, "mp4" if a.mp4 else "mkv", a.crf, a.preset
    opts.nvenc = a.nvenc
    opts.audio_convert, opts.minutes, opts.outdir, opts.overwrite = a.audio_convert, a.minutes, a.outdir, a.overwrite
    if info.has_mvc:
        if a.base:
            opts.base_view = a.base
        elif not info.base_view:
            sys.exit("The file does not say which eye is the base view; use --base left|right")
    else:
        opts.src_layout = a.from_layout or info.layout or ""
        opts.right_first = True if a.right_first else None
        if not opts.src_layout:
            sys.exit("Not a 3D Blu-ray MKV and no SBS/TAB layout found; use --from-layout sbs|tab if it is packed 3D")
        if not a.sbs and not a.tab:
            opts.outputs = ("tab",) if opts.src_layout == "sbs" else ("sbs",)
    if opts.container == "mp4":
        opts.subs = tuple(t.index for t in subs_usable(info, "mp4"))
    kind = (f"base view {opts.base_view}" if info.has_mvc else
            f"packed {opts.src_layout.upper()} (from {info.layout_from or 'command line'})")
    print(f"{info.width}x{info.height} {info.fps_float:.3f} fps, {info.duration / 60:.1f} min, {kind}")
    last = [-1]

    def prog(f, text=""):
        pct = int(f * 100)
        if pct != last[0]:
            last[0] = pct
            print(f"\r{pct:3d}%  {text}   ", end="", flush=True)
    try:
        convert(info, opts, progress=prog)
    except (ConvertError, Cancelled) as e:
        print(f"\n{e}")
        sys.exit(1)
    print()


if __name__ == "__main__":
    main()
