#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Small Tk front end for mvc3d.py: pick a 3D Blu-ray MKV (AVC + MVC, as made by MakeMKV) and
write SBS and/or TAB versions of it. The work runs in a background thread."""
import json
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

import mvc3d
from tk_style import (AMBER, BORDER, GREEN, MUTED, NAVY, PRIMARY, RED, TEXT, ThinScrollbar,
                      apply_theme, enable_high_dpi, flat_button, pick_family, section)

SETTINGS_FILE = Path.home() / ".video_3dmkv_gui.json"
DEFAULTS = {"input_dir": "", "output_dir": "", "sbs": True, "tab": True, "full": False,
            "container": "mkv", "crf": "20", "preset": "medium", "nvenc": False, "audio_convert": "ac3"}
CHECKED, UNCHECKED = "\u2611", "\u2610"


class App:
    def __init__(self, root):
        self.root = root
        root.title("3D MKV Converter")
        root.geometry("800x995")
        root.minsize(700, 850)
        root.configure(bg="white")
        icon = Path(__file__).resolve().parent / "mvc3d.png"
        if icon.exists():
            try:
                self._icon = tk.PhotoImage(file=str(icon))
                root.iconphoto(True, self._icon)
            except tk.TclError:
                pass
        self.ui = pick_family(root, "Segoe UI", "Noto Sans", "DejaVu Sans",
                              fallback=tkfont.nametofont("TkDefaultFont").actual("family"))
        self.mono = pick_family(root, "Consolas", "DejaVu Sans Mono", "Liberation Mono",
                                fallback=tkfont.nametofont("TkFixedFont").actual("family"))
        apply_theme(self.ui)
        st = ttk.Style()
        st.configure("TRadiobutton", background="white", foreground=TEXT, font=(self.ui, 11))
        st.map("TRadiobutton", background=[("active", "white")],
               indicatorcolor=[("selected", PRIMARY), ("!selected", "white")])
        st.configure("TCombobox", fieldbackground="white", bordercolor=BORDER, lightcolor=BORDER,
                     darkcolor=BORDER, padding=3, foreground=TEXT, arrowcolor=MUTED)
        st.map("TCombobox", fieldbackground=[("readonly", "white")], foreground=[("readonly", TEXT)])
        root.option_add("*TCombobox*Listbox.font", (self.ui, 11))

        s = dict(DEFAULTS)
        try:
            s.update(json.loads(SETTINGS_FILE.read_text()))
        except (OSError, ValueError):
            pass
        self.v_src = tk.StringVar()
        self.v_out = tk.StringVar(value=s["output_dir"])
        self.v_sbs = tk.BooleanVar(value=bool(s["sbs"]))
        self.v_tab = tk.BooleanVar(value=bool(s["tab"]))
        self.v_full = tk.IntVar(value=1 if s["full"] else 0)
        self.v_cont = tk.StringVar(value=s["container"])
        self.v_crf = tk.StringVar(value=str(s["crf"]))
        self.v_preset = tk.StringVar(value=s["preset"])
        self.v_aconv = tk.StringVar(value=s["audio_convert"])
        self.v_nv = tk.IntVar(value=int(bool(s.get("nvenc"))))
        self.v_min = tk.StringVar(value="")
        self.v_base = tk.StringVar(value="")
        self.v_layout = tk.StringVar(value="")     # packed (non-MVC) source: "sbs" / "tab"
        self.v_rf = tk.BooleanVar(value=False)     # packed source: right eye first
        self.input_dir = s["input_dir"]
        self.info = None
        self.keep = {}                   # track index -> bool
        self.q = queue.Queue()
        self.cancel = threading.Event()
        self.worker = None
        self.started = 0.0
        self.build()
        self.check_tools()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self.poll)

    # ---- layout ----------------------------------------------------------------------
    def label(self, parent, text, color=TEXT, **kw):
        return tk.Label(parent, text=text, font=(self.ui, 11), fg=color, bg="white", anchor="w", **kw)

    def build(self):
        ui = self.ui
        main = tk.Frame(self.root, bg="white")
        main.pack(fill=tk.BOTH, expand=True, padx=15, pady=(10, 15))
        head = tk.Frame(main, bg="white")
        head.pack(fill=tk.X, pady=(0, 8))
        tk.Label(head, text="3D MKV Converter", font=(ui, 18), fg=PRIMARY, bg="white").pack(side=tk.LEFT)
        flat_button(head, "Close", self.on_close, ui).pack(side=tk.RIGHT)

        # source
        outer, box = section(main, "Source (3D Blu-ray MKV, or an SBS / TAB file to repack)", ui)
        outer.pack(fill=tk.X, pady=(0, 8))
        row = tk.Frame(box, bg="white")
        row.pack(fill=tk.X, padx=8, pady=(8, 4))
        ttk.Entry(row, textvariable=self.v_src, state="readonly").pack(side=tk.LEFT, fill=tk.X, expand=True)
        flat_button(row, "Browse\u2026", self.browse_src, ui, primary=False).pack(side=tk.LEFT, padx=(8, 0))
        self.l_info = self.label(box, "No file chosen.", MUTED)
        self.l_info.pack(fill=tk.X, padx=10)
        row = self.row_base = tk.Frame(box, bg="white")
        row.pack(fill=tk.X, padx=8, pady=(2, 8))
        self.label(row, "Eye in the AVC (base) stream:").pack(side=tk.LEFT, padx=(2, 8))
        ttk.Radiobutton(row, text="Left", variable=self.v_base, value="left").pack(side=tk.LEFT, padx=4)
        ttk.Radiobutton(row, text="Right", variable=self.v_base, value="right").pack(side=tk.LEFT, padx=4)
        self.l_base = self.label(row, "", MUTED)
        self.l_base.pack(side=tk.LEFT, padx=10)
        row = self.row_layout = tk.Frame(box, bg="white")       # shown instead of row_base for packed files
        self.label(row, "Source layout:").pack(side=tk.LEFT, padx=(2, 8))
        ttk.Radiobutton(row, text="Side by side", variable=self.v_layout, value="sbs").pack(side=tk.LEFT, padx=4)
        ttk.Radiobutton(row, text="Top and bottom", variable=self.v_layout, value="tab").pack(side=tk.LEFT, padx=4)
        ttk.Checkbutton(row, text="Right eye first", variable=self.v_rf).pack(side=tk.LEFT, padx=12)
        self.l_layout = self.label(row, "", MUTED)
        self.l_layout.pack(side=tk.LEFT, padx=6)

        # output
        outer, box = section(main, "Output", ui)
        outer.pack(fill=tk.X, pady=(0, 8))
        row = tk.Frame(box, bg="white")
        row.pack(fill=tk.X, padx=8, pady=(8, 2))
        self.label(row, "Make:", MUTED).pack(side=tk.LEFT, padx=(2, 8))
        ttk.Checkbutton(row, text="Side by side (SBS)", variable=self.v_sbs).pack(side=tk.LEFT, padx=4)
        ttk.Checkbutton(row, text="Top and bottom (TAB)", variable=self.v_tab).pack(side=tk.LEFT, padx=12)
        self.label(row, "Resolution:", MUTED).pack(side=tk.LEFT, padx=(20, 8))
        ttk.Radiobutton(row, text="Half", variable=self.v_full, value=0).pack(side=tk.LEFT, padx=4)
        self.rb_full = ttk.Radiobutton(row, text="Full", variable=self.v_full, value=1)
        self.rb_full.pack(side=tk.LEFT, padx=4)
        row = tk.Frame(box, bg="white")
        row.pack(fill=tk.X, padx=8, pady=2)
        self.label(row, "File type:", MUTED).pack(side=tk.LEFT, padx=(2, 8))
        ttk.Radiobutton(row, text="MKV (keeps all tracks)", variable=self.v_cont, value="mkv",
                        command=self.refresh_tracks).pack(side=tk.LEFT, padx=4)
        ttk.Radiobutton(row, text="MP4", variable=self.v_cont, value="mp4",
                        command=self.refresh_tracks).pack(side=tk.LEFT, padx=12)
        self.label(row, "Quality (CRF):", MUTED).pack(side=tk.LEFT, padx=(20, 6))
        ttk.Entry(row, textvariable=self.v_crf, width=4).pack(side=tk.LEFT)
        self.label(row, "Speed:", MUTED).pack(side=tk.LEFT, padx=(16, 6))
        self.cb_preset = ttk.Combobox(row, textvariable=self.v_preset, values=mvc3d.PRESETS, width=15,
                                      state="readonly")
        self.cb_preset.pack(side=tk.LEFT)
        row = tk.Frame(box, bg="white")
        row.pack(fill=tk.X, padx=8, pady=2)
        self.label(row, "Encoder:", MUTED).pack(side=tk.LEFT, padx=(2, 8))
        self.cb_nv = ttk.Checkbutton(row, text="Use the graphics card (NVENC)", variable=self.v_nv,
                                     command=self.update_encoder)
        self.cb_nv.pack(side=tk.LEFT, padx=4)
        self.l_nv = self.label(row, "", MUTED)
        self.l_nv.pack(side=tk.LEFT, padx=12)
        row = tk.Frame(box, bg="white")
        row.pack(fill=tk.X, padx=8, pady=2)
        self.label(row, "Save in:", MUTED).pack(side=tk.LEFT, padx=(2, 8))
        ttk.Entry(row, textvariable=self.v_out).pack(side=tk.LEFT, fill=tk.X, expand=True)
        flat_button(row, "Browse\u2026", self.browse_out, ui, primary=False).pack(side=tk.LEFT, padx=(8, 0))
        row = tk.Frame(box, bg="white")
        row.pack(fill=tk.X, padx=8, pady=(2, 8))
        self.label(row, "(empty = next to the source file)   Test run, only the first", MUTED).pack(side=tk.LEFT, padx=2)
        ttk.Entry(row, textvariable=self.v_min, width=4).pack(side=tk.LEFT, padx=6)
        self.label(row, "minutes (empty = whole movie)", MUTED).pack(side=tk.LEFT)
        self.l_note = tk.Label(box, text="", font=(ui, 11), fg=AMBER, bg="white", anchor="w", justify="left",
                               wraplength=720)
        self.l_note.pack(fill=tk.X, padx=10, pady=(0, 6))
        for v in (self.v_sbs, self.v_tab, self.v_full, self.v_layout):
            v.trace_add("write", lambda *a: self.update_note())
        self.v_cont.trace_add("write", lambda *a: self.update_encoder())
        self.update_encoder()

        # tracks
        outer, box = section(main, "Audio and subtitles (click a row to keep or drop it)", ui)
        outer.pack(fill=tk.X, pady=(0, 8))
        wrap = tk.Frame(box, bg="white")
        wrap.pack(fill=tk.X)
        self.tree = ttk.Treeview(wrap, columns=("keep", "kind", "desc", "note"), show="headings",
                                 height=6, selectmode="none")
        for c, t, w in (("keep", "Keep", 50), ("kind", "Type", 90), ("desc", "Track", 420), ("note", "In output", 190)):
            self.tree.heading(c, text=t, anchor="w")
            self.tree.column(c, width=w, anchor="w", stretch=(c == "desc"))
        self.tree.pack(fill=tk.X)
        self.tree.tag_configure("off", foreground="#999999")
        self.tree.bind("<Button-1>", self.on_tree_click)
        self.hint = self.label(self.tree, "Choose a file to list its tracks.", MUTED)
        self.hint.place(relx=0.5, rely=0.55, anchor="center")
        row = tk.Frame(box, bg="white")
        row.pack(fill=tk.X, padx=8, pady=(4, 8))
        self.label(row, "MP4 cannot hold DTS, TrueHD or picture subtitles. Convert such audio to:", MUTED).pack(side=tk.LEFT, padx=2)
        ttk.Combobox(row, textvariable=self.v_aconv, values=["ac3", "aac"], width=5, state="readonly"
                     ).pack(side=tk.LEFT, padx=6)
        self.v_aconv.trace_add("write", lambda *a: self.refresh_tracks())

        # run
        row = tk.Frame(main, bg="white")
        row.pack(fill=tk.X, pady=(0, 6))
        self.b_start = flat_button(row, "Start", self.start, self.ui)
        self.b_start.pack(side=tk.LEFT)
        self.b_stop = flat_button(row, "Stop", self.stop, self.ui, primary=False)
        self.b_stop.pack(side=tk.LEFT, padx=10)
        self.b_stop.configure(state=tk.DISABLED)
        self.l_status = self.label(row, "", MUTED)
        self.l_status.pack(side=tk.LEFT, padx=10)
        self.bar = ttk.Progressbar(main, style="Red.Horizontal.TProgressbar", maximum=1000)
        self.bar.pack(fill=tk.X, pady=(0, 8))
        outer, box = section(main, "Log", ui, expand=True)
        outer.pack(fill=tk.BOTH, expand=True)
        self.log = tk.Text(box, bg="white", fg=TEXT, relief=tk.FLAT, borderwidth=0, highlightthickness=0,
                           font=(self.mono, 10), padx=8, pady=6, wrap="word", height=6, state="disabled")
        self.log.pack(fill=tk.BOTH, expand=True)
        sb = ThinScrollbar(box, command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        for tag, col in (("ok", GREEN), ("err", RED), ("warn", AMBER)):
            self.log.tag_configure(tag, foreground=col)

    # ---- helpers ---------------------------------------------------------------------
    def log_line(self, text, tag=None):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag or ())
        self.log.see("end")
        self.log.configure(state="disabled")

    def check_tools(self):
        _, missing = mvc3d.check_tools()
        if missing:
            help_text = mvc3d.install_help(missing)
            self.log_line("Missing programs: " + ", ".join(missing), "err")
            for line in help_text.splitlines():
                self.log_line(line, "warn")
            self.root.after(400, lambda: messagebox.showwarning(
                "Programs missing",
                "This program needs: " + ", ".join(missing) + "\n\n" + help_text))

    def save_settings(self):
        d = {"input_dir": self.input_dir, "output_dir": self.v_out.get(), "sbs": self.v_sbs.get(),
             "tab": self.v_tab.get(), "full": bool(self.v_full.get()), "container": self.v_cont.get(),
             "crf": self.v_crf.get(), "preset": self.v_preset.get(), "nvenc": bool(self.v_nv.get()), "audio_convert": self.v_aconv.get()}
        try:
            SETTINGS_FILE.write_text(json.dumps(d, indent=1))
        except OSError:
            pass

    def browse_src(self):
        path = filedialog.askopenfilename(initialdir=self.input_dir or None, title="3D MKV",
                                          filetypes=[("Matroska", "*.mkv"), ("All files", "*.*")])
        if path:
            self.load(str(Path(path).resolve()))

    def browse_out(self):
        d = filedialog.askdirectory(initialdir=self.v_out.get() or self.input_dir or None)
        if d:
            self.v_out.set(d)

    def load(self, path):
        try:
            info = mvc3d.probe(path)
        except mvc3d.ConvertError as e:
            messagebox.showerror("Cannot read file", str(e))
            return
        self.info = info
        self.input_dir = str(Path(path).parent)
        self.v_src.set(path)
        h, m = divmod(int(info.duration // 60), 60)
        self.l_info.configure(text=f"{info.width}x{info.height} \u00b7 {info.fps_float:.3f} fps \u00b7 {h}h{m:02d}m"
                                   f" \u00b7 {len(info.audio)} audio, {len(info.subs)} subtitle tracks")
        if info.has_mvc:
            self.row_layout.pack_forget()
            self.row_base.pack(fill=tk.X, padx=8, pady=(2, 8))
            if info.base_view:
                self.v_base.set(info.base_view)
                self.l_base.configure(text=f"(read from the file: {info.base_view} eye first)", fg=MUTED)
            else:
                self.v_base.set("")
                self.l_base.configure(text="The file does not say \u2013 you must choose", fg=AMBER)
        else:
            self.row_base.pack_forget()
            self.row_layout.pack(fill=tk.X, padx=8, pady=(2, 8))
            self.v_layout.set(info.layout or "")
            self.v_rf.set(info.right_first)
            if info.layout:
                self.l_layout.configure(text=f"(from {info.layout_from})", fg=MUTED)
                self.l_info.configure(text=self.l_info.cget("text") + " \u00b7 no MVC view: will be repacked")
            else:
                self.l_layout.configure(text="Not recognised as 3D \u2013 choose if it is SBS or TAB", fg=AMBER)
        self.update_note()
        self.keep = {t.index: True for t in info.audio + info.subs}
        self.log_line(f"Opened {Path(path).name}")
        self.refresh_tracks()

    def update_note(self):
        """Resolution options and the detail-loss warning for repacking a SBS/TAB file."""
        info = self.info
        packed = bool(info and not info.has_mvc)
        full_ok = True
        text = ""
        if packed and self.v_layout.get():
            full_ok = mvc3d.reference_eye(self.v_layout.get(), info.width, info.height)[2]
            if not full_ok:
                self.v_full.set(0)
            o = mvc3d.Options(src_layout=self.v_layout.get(), full=bool(self.v_full.get()))
            lines = [mvc3d.conversion_note(info, o, m) for m, v in (("sbs", self.v_sbs), ("tab", self.v_tab))
                     if v.get() and (m != o.src_layout or (full_ok and not o.full))]
            if lines:
                text = "Repacking re-encodes the picture.  " + ";  ".join(lines) + \
                       ".  The original 3D Blu-ray MKV gives the best quality."
            if not full_ok:
                text += "  (Full resolution is off: the source is a half-resolution file.)"
        self.rb_full.configure(state=tk.NORMAL if full_ok else tk.DISABLED)
        self.l_note.configure(text=text)

    def update_encoder(self):
        """NVENC checkbox: only offered when an NVIDIA encoder works; explains the MP4 catch."""
        if not mvc3d.nvenc_available():
            self.v_nv.set(0)
            self.cb_nv.state(["disabled"])
            self.l_nv.configure(text="(no NVIDIA encoder found)", fg=MUTED)
        elif self.v_nv.get():
            if self.v_cont.get() == "mp4":
                self.l_nv.configure(text="MP4 will carry no 3D flag in the video", fg=AMBER)
            else:
                self.l_nv.configure(text="several times faster; quality is set by CRF + 4", fg=MUTED)
        else:
            self.l_nv.configure(text="optional: much faster, slightly different file", fg=MUTED)
        self.cb_preset.configure(state="disabled" if self.v_nv.get() else "readonly")

    def refresh_tracks(self):
        self.tree.delete(*self.tree.get_children())
        if not self.info:
            return
        self.hint.place_forget()
        mp4 = self.v_cont.get() == "mp4"
        for t in self.info.audio + self.info.subs:
            usable = True
            if t.kind == "audio":
                note = "copied"
                if mp4 and t.codec_id not in mvc3d.MP4_AUDIO_OK:
                    note = "converted to " + self.v_aconv.get().upper()
            else:
                usable = not mp4 or t.codec_id in mvc3d.MP4_TEXT_SUBS
                note = "copied" if usable else "not possible in MP4"
            on = self.keep.get(t.index, True) and usable
            self.tree.insert("", "end", iid=str(t.index), tags=() if on else ("off",),
                             values=(CHECKED if on else UNCHECKED, "Audio" if t.kind == "audio" else "Subtitles",
                                     t.describe(), note if on else (note if not usable else "dropped")))

    def on_tree_click(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid or not self.info:
            return "break"
        t = next(t for t in self.info.audio + self.info.subs if str(t.index) == iid)
        if self.v_cont.get() == "mp4" and t.kind == "subtitles" and t.codec_id not in mvc3d.MP4_TEXT_SUBS:
            return "break"
        self.keep[t.index] = not self.keep.get(t.index, True)
        self.refresh_tracks()
        return "break"

    # ---- running ---------------------------------------------------------------------
    def build_options(self):
        info = self.info
        o = mvc3d.Options()
        o.outputs = tuple(m for m, v in (("sbs", self.v_sbs), ("tab", self.v_tab)) if v.get())
        if not o.outputs:
            raise ValueError("Tick SBS and/or TAB.")
        if info.has_mvc:
            if self.v_base.get() not in ("left", "right"):
                raise ValueError("Choose which eye is in the AVC stream.")
            o.base_view = self.v_base.get()
        else:
            if self.v_layout.get() not in ("sbs", "tab"):
                raise ValueError("This file has no second (MVC) view. If it is a packed 3D file, "
                                 "choose its layout (side by side or top and bottom).")
            o.src_layout = self.v_layout.get()
            o.right_first = self.v_rf.get()
        o.full = bool(self.v_full.get())
        o.container = self.v_cont.get()
        try:
            o.crf = int(self.v_crf.get())
            assert 0 <= o.crf <= 51
        except (ValueError, AssertionError):
            raise ValueError("Quality (CRF) must be a number from 0 to 51 (18-23 is typical).")
        o.preset = self.v_preset.get()
        o.nvenc = bool(self.v_nv.get())
        o.audio_convert = self.v_aconv.get()
        o.outdir = self.v_out.get().strip()
        txt = self.v_min.get().strip()
        try:
            o.minutes = float(txt) if txt else 0
        except ValueError:
            raise ValueError("Test minutes must be a number.")
        usable = {t.index for t in mvc3d.subs_usable(info, o.container)}
        o.audio = tuple(t.index for t in info.audio if self.keep.get(t.index, True))
        o.subs = tuple(t.index for t in info.subs if self.keep.get(t.index, True) and t.index in usable)
        return o

    def start(self):
        if not self.info:
            messagebox.showinfo("3D MKV Converter", "Choose a 3D MKV file first.")
            return
        try:
            opts = self.build_options()
        except ValueError as e:
            messagebox.showinfo("3D MKV Converter", str(e))
            return
        try:
            modes = mvc3d.check_job(self.info, opts)
        except mvc3d.ConvertError as e:
            messagebox.showinfo("3D MKV Converter", str(e))
            return
        existing = [p for p in (mvc3d.output_path(self.info, opts, m) for m in modes) if p.exists()]
        if existing:
            if not messagebox.askyesno("Overwrite?", "These files already exist:\n\n" +
                                       "\n".join(p.name for p in existing) + "\n\nOverwrite them?"):
                return
            opts.overwrite = True
        self.save_settings()
        self.cancel.clear()
        self.b_start.configure(state=tk.DISABLED)
        self.b_stop.configure(state=tk.NORMAL)
        self.bar.configure(value=0)
        self.started = time.time()
        what = " + ".join(m.upper() for m in modes)
        self.log_line(f"Converting to {what}, {'full' if opts.full else 'half'} resolution, {opts.container.upper()}, "
                      f"CRF {opts.crf}, " + ("NVENC" if opts.nvenc else opts.preset) + (f", first {opts.minutes:g} min only" if opts.minutes else ""))
        self.worker = threading.Thread(target=self.run, args=(self.info, opts), daemon=True)
        self.worker.start()

    def run(self, info, opts):
        try:
            done = mvc3d.convert(info, opts, log=lambda t: self.q.put(("log", t, None)),
                                 progress=lambda f, t="": self.q.put(("progress", f, t)), cancel=self.cancel)
            self.q.put(("done", done, None))
        except mvc3d.Cancelled:
            self.q.put(("cancelled", None, None))
        except Exception as e:
            self.q.put(("error", str(e), None))

    def stop(self):
        self.cancel.set()
        self.l_status.configure(text="Stopping\u2026", fg=AMBER)

    def poll(self):
        try:
            while True:
                kind, a, b = self.q.get_nowait()
                if kind == "log":
                    self.log_line(a)
                elif kind == "progress":
                    self.bar.configure(value=a * 1000)
                    el = time.time() - self.started
                    eta = f", about {int(el / a / 60 - el / 60) + 1} min left" if a > 0.02 else ""
                    self.l_status.configure(text=f"{a * 100:.0f}%  {b}{eta}", fg=MUTED)
                elif kind == "done":
                    self.log_line("Finished.", "ok")
                    self.finish("Finished", GREEN)
                elif kind == "cancelled":
                    self.log_line("Stopped.", "warn")
                    self.finish("Stopped", AMBER)
                elif kind == "error":
                    self.log_line(a, "err")
                    self.finish("Failed", RED)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def finish(self, text, color):
        self.b_start.configure(state=tk.NORMAL)
        self.b_stop.configure(state=tk.DISABLED)
        self.l_status.configure(text=text, fg=color)

    def on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno("Quit", "A conversion is running. Stop it and quit?"):
                return
            self.cancel.set()
            self.worker.join(timeout=5)
        self.save_settings()
        self.root.destroy()


def main():
    import sys
    enable_high_dpi()
    root = tk.Tk()
    app = App(root)
    if len(sys.argv) > 1:
        app.load(str(Path(sys.argv[1]).resolve()))
    root.mainloop()


if __name__ == "__main__":
    main()
