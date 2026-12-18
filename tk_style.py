# SPDX-License-Identifier: GPL-3.0-or-later
"""Reference look for Python/Tk apps (from video_cleanup_gui.py, after mk_ssh).

White panels, soft brick-red flat buttons, slate-blue headings, no bold text, thin
auto-hiding scrollbars, clam theme. Copy this file into a project (or paste the pieces
into a single-file app) rather than importing it from ~/.claude.

    root = tk.Tk()
    ui = pick_family(root, "Segoe UI", "Noto Sans", "DejaVu Sans",
                     fallback=tkfont.nametofont("TkDefaultFont").actual("family"))
    mono = pick_family(root, "Consolas", "DejaVu Sans Mono", "Liberation Mono",
                       fallback=tkfont.nametofont("TkFixedFont").actual("family"))
    root.configure(bg="white")
    apply_theme(ui)                              # once, before building widgets
    flat_button(parent, "Save", cb, ui)          # primary (red)
    flat_button(parent, "Cancel", cb, ui, primary=False)   # secondary (outlined)
    outer, box = section(parent, "Title", ui)    # heading + bordered white box
    ThinScrollbar(box, command=widget.yview)     # overlay; widget.configure(yscrollcommand=sb.set)

Run this file to see a demo window.
"""
import platform
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

PRIMARY = "#9b3d3d"        # soft brick red: primary buttons, progress, title
PRIMARY_HOVER = "#b04f4f"
NAVY = "#3d5a8a"           # slate blue: headings, table header
BORDER = "#d0d0d0"
TEXT = "#333333"
MUTED = "#666666"
SELECT = "#0078d4"         # selected row
HOVER_BG = "#f0f4ff"
SURFACE = "#f3f4f7"        # table header / disabled fields
GREEN = "#1a7f37"
RED = "#cf222e"
AMBER = "#9a6700"


def enable_high_dpi():
    """Call before creating the root window (sharp text on high-DPI Windows)."""
    if platform.system() == "Windows":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def pick_family(root, *candidates, fallback):
    """First installed font family from candidates (Segoe UI/Consolas aren't on Linux)."""
    installed = set(tkfont.families(root))
    return next((c for c in candidates if c in installed), fallback)


def apply_theme(ui):
    """ttk styles: clam theme (platform themes ignore colours), flat table, red progress."""
    st = ttk.Style()
    st.theme_use("clam")
    st.configure("TEntry", fieldbackground="white", bordercolor=BORDER,
                 lightcolor=BORDER, darkcolor=BORDER, padding=4, foreground=TEXT)
    st.map("TEntry", fieldbackground=[("disabled", SURFACE)],
           foreground=[("disabled", "#999999")])
    st.configure("TCheckbutton", background="white", foreground=TEXT, font=(ui, 11))
    st.map("TCheckbutton", background=[("active", "white")],
           indicatorcolor=[("selected", PRIMARY), ("!selected", "white")],
           foreground=[("disabled", "#999999")])
    st.configure("Treeview", background="white", fieldbackground="white",
                 foreground=TEXT, rowheight=28, borderwidth=0, font=(ui, 11))
    st.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])   # no focus box
    st.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", "white")])
    st.configure("Treeview.Heading", background=SURFACE, foreground=NAVY,
                 font=(ui, 11), relief="flat", padding=(8, 6), borderwidth=0)
    st.map("Treeview.Heading", background=[("active", "#e8eaf0")])
    st.configure("Red.Horizontal.TProgressbar", troughcolor="#eceef2",
                 background=PRIMARY, bordercolor="#eceef2", lightcolor=PRIMARY,
                 darkcolor=PRIMARY, thickness=8)


def flat_button(parent, text, command, ui, primary=True):
    """Flat button: red with white text (primary) or white with a border (secondary).
    No bold."""
    if primary:
        bg, fg, hover, off = PRIMARY, "white", PRIMARY_HOVER, "#ecd0d0"
    else:
        bg, fg, hover, off = "white", PRIMARY, "#f7eaea", "#b8b8b8"
    return tk.Button(parent, text=text, command=command, bg=bg, fg=fg,
                     activebackground=hover, activeforeground=fg, disabledforeground=off,
                     font=(ui, 11), relief=tk.FLAT, borderwidth=0, padx=14, pady=6,
                     cursor="hand2", highlightthickness=0 if primary else 1,
                     highlightbackground=BORDER, highlightcolor=BORDER)


def section(parent, title, ui, expand=False):
    """Slate-blue heading above a thin-bordered white box. Returns (outer, box)."""
    outer = tk.Frame(parent, bg="white")
    tk.Label(outer, text=title, font=(ui, 12), fg=NAVY, bg="white", anchor="w"
             ).pack(fill=tk.X, pady=(0, 4))
    box = tk.Frame(outer, bg="white", highlightthickness=1, highlightbackground=BORDER)
    box.pack(fill=tk.BOTH, expand=expand)
    return outer, box


class ThinScrollbar(tk.Canvas):
    """Minimal overlay scrollbar (from mk_ssh): a thin pill-shaped thumb drawn on a small
    canvas, overlaid on the scrolled widget's edge. Auto-hides when the content fits
    (place/place_forget, so there is no layout shift), supports click-to-jump, thumb
    dragging and hover highlight. Speaks the standard scrollbar protocol: point the
    widget's yscrollcommand at .set() and use the widget's yview as command."""

    THUMB = "#c8ccd4"
    THUMB_ACTIVE = "#9aa0a8"
    THICKNESS = 10
    MIN_THUMB = 24          # px: keep the thumb grabbable

    def __init__(self, master, orient="vertical", command=None, bg="white"):
        self.orient = orient
        self.command = command
        self._first, self._last = 0.0, 1.0
        self._visible = False
        self._drag_y = self._drag_x = 0
        self._drag_first = 0.0
        w, h = (self.THICKNESS, 100) if orient == "vertical" else (100, self.THICKNESS)
        super().__init__(master, width=w, height=h, bg=bg,
                         highlightthickness=0, bd=0, cursor="arrow")
        self.bind("<Button-1>", self._on_click)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", lambda e: self._paint(active=False))
        self.bind("<Enter>", lambda e: self._paint(active=True))
        self.bind("<Leave>", lambda e: self._paint(active=False))
        self.bind("<Configure>", lambda e: self._paint())

    def set(self, first, last):
        self._first, self._last = float(first), float(last)
        self._relayout()

    def _needed(self):
        return self._last - self._first < 1.0

    def _relayout(self):
        if self._needed():
            if not self._visible:
                if self.orient == "vertical":
                    self.place(relx=1.0, rely=0.0, relheight=1.0, anchor="ne",
                               width=self.THICKNESS)
                else:
                    self.place(relx=0.0, rely=1.0, relwidth=1.0, anchor="sw",
                               height=self.THICKNESS)
                self._visible = True
                self.update_idletasks()
            self._paint()
        elif self._visible:
            self.place_forget()
            self._visible = False

    def _metrics(self):
        """Return (track_length, thumb_length, scrollable_track, thumb_start)."""
        length = self.winfo_height() if self.orient == "vertical" else self.winfo_width()
        span = self._last - self._first
        thumb_len = max(span * length, self.MIN_THUMB)
        track = max(length - thumb_len, 1)
        return length, thumb_len, track, self._first * track

    def _paint(self, active=False):
        self.delete("all")
        if not self._needed():
            return
        color = self.THUMB_ACTIVE if active else self.THUMB
        _, thumb_len, _, start = self._metrics()
        if self.orient == "vertical":
            t = self.winfo_width()
            x0, x1, y0, y1 = 2, t - 2, start, start + thumb_len
        else:
            t = self.winfo_height()
            y0, y1, x0, x1 = 2, t - 2, start, start + thumb_len
        r = (x1 - x0) / 2.0
        if thumb_len >= 2 * r and r > 0:       # pill: rounded caps + body
            self.create_rectangle(x0, y0 + r, x1, y1 - r, fill=color, outline=color)
            self.create_oval(x0, y0, x1, y0 + 2 * r, fill=color, outline=color)
            self.create_oval(x0, y1 - 2 * r, x1, y1, fill=color, outline=color)
        else:
            self.create_rectangle(x0, y0, x1, y1, fill=color, outline=color)

    def _on_click(self, e):
        _, thumb_len, track, start = self._metrics()
        if self.orient == "vertical":
            pos, other, thick = e.y, e.x, self.winfo_width()
        else:
            pos, other, thick = e.x, e.y, self.winfo_height()
        in_band = 0 <= other <= thick
        if in_band and start <= pos <= start + thumb_len:      # start dragging
            if self.orient == "vertical":
                self._drag_y = e.y
            else:
                self._drag_x = e.x
            self._drag_first = self._first
            self._paint(active=True)
        elif in_band:                                          # jump: centre thumb on click
            frac = (pos - thumb_len / 2) / track
            self.command("moveto", max(0.0, min(frac, 1.0 - (self._last - self._first))))

    def _on_drag(self, e):
        _, _, track, _ = self._metrics()
        delta = e.y - self._drag_y if self.orient == "vertical" else e.x - self._drag_x
        frac = self._drag_first + delta / track
        self.command("moveto", max(0.0, min(frac, 1.0 - (self._last - self._first))))
        self._paint(active=True)


if __name__ == "__main__":
    enable_high_dpi()
    root = tk.Tk()
    root.title("Demo")
    root.geometry("560x420")
    root.configure(bg="white")
    ui = pick_family(root, "Segoe UI", "Noto Sans", "DejaVu Sans",
                     fallback=tkfont.nametofont("TkDefaultFont").actual("family"))
    apply_theme(ui)
    main = tk.Frame(root, bg="white")
    main.pack(fill=tk.BOTH, expand=True, padx=15, pady=(10, 15))
    head = tk.Frame(main, bg="white")
    head.pack(fill=tk.X, pady=(0, 8))
    tk.Label(head, text="Demo", font=(ui, 18), fg=PRIMARY, bg="white").pack(side=tk.LEFT)
    flat_button(head, "Close", root.destroy, ui).pack(side=tk.RIGHT)
    outer, box = section(main, "Items", ui, expand=True)
    outer.pack(fill=tk.BOTH, expand=True)
    lb = tk.Text(box, bg="white", relief=tk.FLAT, borderwidth=0, highlightthickness=0,
                 font=(ui, 11), padx=8, pady=6)
    lb.pack(fill=tk.BOTH, expand=True)
    sb = ThinScrollbar(box, command=lb.yview)
    lb.configure(yscrollcommand=sb.set)
    lb.insert("end", "\n".join(f"Line {i}" for i in range(60)))
    row = tk.Frame(main, bg="white")
    row.pack(fill=tk.X, pady=(10, 0))
    flat_button(row, "Primary", None, ui).pack(side=tk.LEFT)
    flat_button(row, "Secondary", None, ui, primary=False).pack(side=tk.LEFT, padx=10)
    ttk.Progressbar(main, style="Red.Horizontal.TProgressbar", value=60).pack(fill=tk.X, pady=8)
    root.mainloop()
