"""
iDeaMarket Photo Shrinker
Compress images for your website: smaller images load faster, use less bandwidth,
and help your search ranking (SEO). Works 100% offline. Powered by iDeaMarket.
"""

import ctypes
import datetime as dt
import os
import queue
import subprocess
import sys
import threading
import traceback
import webbrowser
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from PIL import Image, ImageTk

import compressor as eng
from compressor import FileResult, Options, collect_images, human_size, run_batch

WHATSAPP_URL = "https://whatsapp.com/channel/0029VariJwQ90x2po1W9Bl0f"
FACEBOOK_URL = "https://web.facebook.com/ideamarketz"

# colours from the iDeaMarket logo and the two flags
BRAND_RED = "#C72127"
BRAND_GOLD = "#FFB700"
BRAND_GREEN = "#007A4D"
BRAND_BLUE = "#002395"
INK = "#1A1A1A"
MUTED = "#6B6B70"
SOFT = "#F5F5F7"
WHITE = "#FFFFFF"
LINE = "#E3E3E8"
OK_GREEN = "#1E8E3E"

# each photo gets the next colour, so the progress bar changes colour as it works
PROGRESS_COLORS = ["#C72127", "#FFB700", "#007A4D", "#002395",
                   "#8D153A", "#FF7F00", "#00A3AD", "#7B3FE4"]

FILE_TYPES = [
    ("Photos", "*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff *.heic *.heif"),
    ("All files", "*.*"),
]

COMPRESSION_CHOICES = [
    ("Same quality - original (recommended)", None),
    ("High - quality 90", 90),
    ("Balanced - quality 80", 80),
    ("Small file - quality 70", 70),
    ("Smallest file - quality 60", 60),
]

# (label, spec): spec is None, ("max", px), ("fit", w, h) or ("crop", w, h)
SIZE_CHOICES = [
    ("Keep original size (same output)", None),
    ("3000 px (very large)", ("max", 3000)),
    ("2000 px (large)", ("max", 2000)),
    ("1920 px (Full HD)", ("max", 1920)),
    ("1280 px (medium)", ("max", 1280)),
    ("1000 x 675 px (fit, keeps shape)", ("fit", 1000, 675)),
    ("1000 x 675 px (exact, cropped)", ("crop", 1000, 675)),
    ("800 px (small, good for web)", ("max", 800)),
]

WIDE_LAYOUT_MIN_WIDTH = 940  # below this the settings card moves under the photo list


def resource_path(relative: str) -> str:
    """Find bundled files both when run from source and when packed into an .exe."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)


def _log_location():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "iDeaMarket Photo Shrinker")
    return folder, os.path.join(folder, "error_log.txt")


def log_error(text: str) -> None:
    """Write a problem to a log file (the .exe has no console). Never raises."""
    try:
        folder, path = _log_location()
        os.makedirs(folder, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"\n[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] v{eng.__version__}\n{text}\n")
    except Exception:
        pass


def summary_line(summary) -> str:
    """Friendly one-line size result. Never shows a negative 'smaller' number."""
    diff = summary.total_before - summary.total_after
    if diff >= 0:
        return f"Saved {human_size(diff)} ({summary.saved_percent:.0f}% smaller)"
    return f"Total is {human_size(-diff)} bigger (HEIC photos are saved as JPEG)"


def open_link(parent, url: str) -> None:
    """Open a web link in the person's default browser."""
    try:
        if not webbrowser.open(url, new=2):
            raise RuntimeError("no browser available")
    except Exception:
        messagebox.showinfo("Open this link",
                            f"Please open this link in your browser:\n\n{url}", parent=parent)


def play_done_sound(root) -> None:
    """Play the 'finished' chime. Falls back to the system beep. Never raises."""
    path = resource_path(os.path.join("assets", "done_chime.wav"))
    try:
        import winsound  # Windows only
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
        return
    except Exception:
        pass
    try:
        root.bell()
    except Exception:
        pass


def open_folder(path: str) -> None:
    """Open a folder in the system file browser (Windows, macOS or Linux)."""
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # noqa: S606 - opening a folder is intended
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        messagebox.showinfo("Output folder", f"Your photos are in:\n{path}")


class ColorProgress(tk.Canvas):
    """Progress bar with a colour and a percentage label that you set each step."""

    def __init__(self, master, height=36):
        super().__init__(master, height=height, bg=WHITE, highlightthickness=0, bd=0)
        self._fraction = 0.0
        self._color = PROGRESS_COLORS[0]
        self._label = ""
        self._font = tkfont.Font(family="Segoe UI Semibold", size=10)
        self.bind("<Configure>", lambda _e: self._draw())

    def set(self, fraction: float, color: str, label: str) -> None:
        self._fraction = max(0.0, min(1.0, fraction))
        self._color = color
        self._label = label
        self._draw()

    def _pill(self, x0, y0, x1, y1, color):
        h = y1 - y0
        if x1 - x0 <= h:
            self.create_oval(x0, y0, x0 + h, y1, fill=color, outline=color)
            return
        self.create_oval(x0, y0, x0 + h, y1, fill=color, outline=color)
        self.create_oval(x1 - h, y0, x1, y1, fill=color, outline=color)
        self.create_rectangle(x0 + h / 2, y0, x1 - h / 2, y1, fill=color, outline=color)

    def _draw(self):
        self.delete("all")
        w = max(1, self.winfo_width())
        h = max(1, self.winfo_height())
        self._pill(0, 0, w, h, LINE)
        fill_w = int(round(w * self._fraction))
        if fill_w > 0:
            self._pill(0, 0, max(fill_w, h), h, self._color)
        if self._label:
            text_w = self._font.measure(self._label) + 26
            cx, cy = w / 2, h / 2
            pill_h = min(h - 6, 26)
            self._pill(cx - text_w / 2, cy - pill_h / 2, cx + text_w / 2, cy + pill_h / 2, WHITE)
            self.create_text(cx, cy, text=self._label, fill=INK, font=self._font)


class PhotoShrinkerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{eng.APP_NAME}  v{eng.__version__}")
        self._images = {}
        self._icon_img = None
        self._wide = None

        # size the window to fit the screen (works on small laptops and big monitors)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        width = min(1180, max(700, sw - 80))
        height = min(820, max(600, sh - 120))
        x, y = max(0, (sw - width) // 2), max(0, (sh - height) // 3)
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.minsize(680, 600)
        self.configure(bg=WHITE)

        self.files: list[Path] = []
        self.output_root = ""
        self.last_output_folder = ""
        self.msg_queue: "queue.Queue[tuple]" = queue.Queue()
        self.cancel_event = threading.Event()
        self.worker = None
        self.running = False
        self._iid_of = {}     # file path -> table row id
        self._path_of = {}    # table row id -> file path
        self._next_iid = 0

        self._setup_style()
        self._load_window_icon()
        self._build_menu()
        self._build_stripe()
        self._build_header()
        self._build_footer()      # packed before the body so it always stays visible
        self._build_body()
        self._refresh_buttons()
        self.after(120, self._poll_queue)

    # ---- images -------------------------------------------------------------
    def _photo(self, name: str, height: int):
        """Load an image from assets, scaled to a height. Returns None if missing."""
        key = (name, height)
        if key not in self._images:
            try:
                im = Image.open(resource_path(os.path.join("assets", name + ".png"))).convert("RGBA")
                width = max(1, round(im.width * height / im.height))
                im = im.resize((width, height), Image.LANCZOS)
                self._images[key] = ImageTk.PhotoImage(im)
            except Exception:
                log_error(traceback.format_exc())
                self._images[key] = None
        return self._images[key]

    def _load_window_icon(self):
        try:
            icon = Image.open(resource_path(os.path.join("assets", "icon_1024.png"))).convert("RGBA")
            self._icon_img = ImageTk.PhotoImage(icon.resize((64, 64), Image.LANCZOS))
            self.iconphoto(True, self._icon_img)
        except Exception:
            log_error(traceback.format_exc())
        try:
            self.iconbitmap(resource_path(os.path.join("assets", "app_icon.ico")))
        except Exception:
            pass  # not fatal: the app works without the window icon

    # ---- style --------------------------------------------------------------
    def _setup_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background=WHITE)
        style.configure("Card.TFrame", background=SOFT)
        style.configure("TLabel", background=WHITE, foreground=INK, font=("Segoe UI", 10))
        style.configure("Card.TLabel", background=SOFT, foreground=INK, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=WHITE, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("CardMuted.TLabel", background=SOFT, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Title.TLabel", background=WHITE, foreground=BRAND_RED,
                        font=("Segoe UI Semibold", 20))
        style.configure("Section.TLabel", background=SOFT, foreground=INK,
                        font=("Segoe UI Semibold", 11))
        style.configure("Summary.TLabel", background=WHITE, foreground=OK_GREEN,
                        font=("Segoe UI Semibold", 11))
        style.configure("Primary.TButton", background=BRAND_RED, foreground=WHITE,
                        font=("Segoe UI Semibold", 11), padding=(18, 9), borderwidth=0)
        style.map("Primary.TButton",
                  background=[("active", "#A21A1F"), ("disabled", "#E8A9AB")],
                  foreground=[("disabled", WHITE)])
        style.configure("TButton", font=("Segoe UI", 10), padding=(10, 6),
                        background=WHITE, foreground=INK, bordercolor=LINE)
        style.map("TButton", background=[("active", SOFT)])
        style.configure("Treeview", font=("Segoe UI", 10), rowheight=26,
                        background=WHITE, fieldbackground=WHITE, foreground=INK,
                        bordercolor=LINE)
        style.configure("Treeview.Heading", font=("Segoe UI Semibold", 10),
                        background=SOFT, foreground=INK, relief="flat")
        style.map("Treeview", background=[("selected", "#F9D6D7")],
                  foreground=[("selected", INK)])
        style.configure("TCheckbutton", background=SOFT, foreground=INK, font=("Segoe UI", 10))
        style.configure("TRadiobutton", background=SOFT, foreground=INK, font=("Segoe UI", 10))
        style.map("TCheckbutton", background=[("active", SOFT)])
        style.map("TRadiobutton", background=[("active", SOFT)])

    # ---- layout -------------------------------------------------------------
    def _build_menu(self):
        menubar = tk.Menu(self)
        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="About iDeaMarket Photo Shrinker", command=self.show_about)
        menubar.add_cascade(label="Help", menu=help_menu)
        self.config(menu=menubar)

    def _build_stripe(self):
        """A thin band in the flag colours across the top of the window."""
        self._stripe = tk.Canvas(self, height=6, bg=WHITE, highlightthickness=0, bd=0)
        self._stripe.pack(fill="x", side="top")
        self._stripe.bind("<Configure>", self._draw_stripe)

    def _draw_stripe(self, _event=None):
        c = self._stripe
        c.delete("all")
        w = max(1, c.winfo_width())
        colors = [BRAND_RED, BRAND_GOLD, BRAND_GREEN, BRAND_BLUE]
        step = w / len(colors)
        for i, col in enumerate(colors):
            c.create_rectangle(i * step, 0, (i + 1) * step + 1, 6, fill=col, outline=col)

    def _build_header(self):
        header = tk.Frame(self, bg=WHITE)
        header.pack(fill="x", side="top", padx=22, pady=(10, 4))
        header.columnconfigure(1, weight=1)

        logo = self._photo("logo_full", 78)
        if logo:
            tk.Label(header, image=logo, bg=WHITE, bd=0).grid(row=0, column=0, rowspan=2,
                                                              padx=(0, 14), sticky="w")
        titles = tk.Frame(header, bg=WHITE)
        titles.grid(row=0, column=1, sticky="w")
        ttk.Label(titles, text=eng.APP_NAME, style="Title.TLabel").pack(anchor="w")
        self._tagline_labels = [
            ttk.Label(titles, text="Compress your website images - faster pages, less bandwidth, "
                                   "better SEO.", style="Muted.TLabel", justify="left"),
            ttk.Label(titles, text="Powered by iDeaMarket  |  100% offline - your photos never "
                                   "leave this computer", style="Muted.TLabel", justify="left"),
        ]
        for lbl in self._tagline_labels:
            lbl.pack(anchor="w")
        header.bind("<Configure>", self._wrap_taglines)

        right = tk.Frame(header, bg=WHITE)
        right.grid(row=0, column=2, rowspan=2, sticky="e")
        self._social_button(right, "whatsapp", "WhatsApp", WHATSAPP_URL).pack(side="left", padx=6)
        self._social_button(right, "facebook", "Facebook", FACEBOOK_URL).pack(side="left", padx=6)
        ttk.Button(right, text="About", command=self.show_about).pack(side="left", padx=(12, 0))

    def _wrap_taglines(self, event=None):
        """Let the header text wrap so it never runs under the social icons."""
        room = max(160, self._header_width() - 430)
        for lbl in self._tagline_labels:
            lbl.configure(wraplength=room)

    def _header_width(self):
        return self._stripe.winfo_width() if self._stripe.winfo_width() > 1 else 900

    def _social_button(self, parent, image_name: str, caption: str, url: str):
        frame = tk.Frame(parent, bg=WHITE, cursor="hand2")
        img = self._photo(image_name, 44)
        icon = tk.Label(frame, image=img, bg=WHITE, bd=0, cursor="hand2")
        icon.pack()
        for widget in (frame, icon):
            widget.bind("<Button-1>", lambda _e, u=url: open_link(self, u))
        return frame

    def _build_footer(self):
        footer = tk.Frame(self, bg=WHITE)
        footer.pack(fill="x", side="bottom", padx=22, pady=(4, 10))

        # credit line with both flags
        credit = tk.Frame(footer, bg=WHITE)
        credit.pack(pady=(0, 8))
        ttk.Label(credit, text="Powered by iDeaMarket  -  Made with love in ",
                  style="Muted.TLabel").pack(side="left")
        flag_za = self._photo("flag_south_africa", 20)
        if flag_za:
            tk.Label(credit, image=flag_za, bg=WHITE, bd=0).pack(side="left", padx=(2, 4))
        ttk.Label(credit, text="and ", style="Muted.TLabel").pack(side="left")
        flag_lk = self._photo("flag_sri_lanka", 20)
        if flag_lk:
            tk.Label(credit, image=flag_lk, bg=WHITE, bd=0).pack(side="left", padx=(2, 4))

        self.progress = ColorProgress(footer, height=36)
        self.progress.pack(fill="x")
        self.progress.set(0, PROGRESS_COLORS[0], "")

        status_row = tk.Frame(footer, bg=WHITE)
        status_row.pack(fill="x", pady=(6, 6))
        self.status_var = tk.StringVar(value="Add photos to begin.")
        ttk.Label(status_row, textvariable=self.status_var, style="Muted.TLabel").pack(
            side="left")
        self.summary_var = tk.StringVar(value="")
        ttk.Label(status_row, textvariable=self.summary_var, style="Summary.TLabel").pack(
            side="right")

        buttons = tk.Frame(footer, bg=WHITE)
        buttons.pack(fill="x")
        self.start_btn = ttk.Button(buttons, text="Start compressing",
                                    style="Primary.TButton", command=self.start)
        self.start_btn.pack(side="left")
        self.cancel_btn = ttk.Button(buttons, text="Cancel", command=self.cancel)
        self.cancel_btn.pack(side="left", padx=8)
        self.open_btn = ttk.Button(buttons, text="Open output folder", command=self.open_output)
        self.open_btn.pack(side="left")

    def _build_body(self):
        self.body = tk.Frame(self, bg=WHITE)
        self.body.pack(fill="both", expand=True, padx=22, pady=(0, 4))
        self.body.bind("<Configure>", self._relayout)

        # ---- photo list card ------------------------------------------------
        self.left = tk.Frame(self.body, bg=WHITE)
        buttons = ttk.Frame(self.left, style="TFrame")
        buttons.pack(fill="x", pady=(0, 8))
        ttk.Button(buttons, text="+ Add photos", command=self.add_photos).pack(side="left")
        ttk.Button(buttons, text="+ Add a whole folder", command=self.add_folder).pack(
            side="left", padx=6)
        ttk.Button(buttons, text="Remove selected", command=self.remove_selected).pack(side="left")
        ttk.Button(buttons, text="Clear all", command=self.clear_all).pack(side="left", padx=6)

        table_frame = ttk.Frame(self.left, style="TFrame")
        table_frame.pack(fill="both", expand=True)
        columns = ("file", "before", "after", "saved", "status")
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings",
                                 selectmode="extended")
        headings = {"file": "Photo", "before": "Size now", "after": "New size",
                    "saved": "Saved", "status": "Status"}
        widths = {"file": 220, "before": 84, "after": 84, "saved": 62, "status": 180}
        for col in columns:
            self.tree.heading(col, text=headings[col])
            anchor = "w" if col in ("file", "status") else "e"
            self.tree.column(col, width=widths[col], minwidth=50, anchor=anchor,
                             stretch=(col in ("file", "status")))
        self.tree.tag_configure("done", foreground=OK_GREEN)
        self.tree.tag_configure("kept", foreground=MUTED)
        self.tree.tag_configure("failed", foreground=BRAND_RED)
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.empty_label = ttk.Label(self.left, text="No photos yet. Click \"Add photos\" "
                                                     "or \"Add a whole folder\" to begin.",
                                     style="Muted.TLabel")
        self.empty_label.pack(pady=(6, 0), anchor="w")

        # ---- settings card (scrolls when the window is short) -----------------
        self.right_outer = tk.Frame(self.body, bg=SOFT)
        self._right_canvas = tk.Canvas(self.right_outer, bg=SOFT, highlightthickness=0, bd=0)
        self._right_scroll = ttk.Scrollbar(self.right_outer, orient="vertical",
                                           command=self._right_canvas.yview)
        self._right_canvas.configure(yscrollcommand=self._right_scroll.set)
        self._right_canvas.pack(side="left", fill="both", expand=True)
        self.right = tk.Frame(self._right_canvas, bg=SOFT)
        self._right_window = self._right_canvas.create_window((0, 0), window=self.right,
                                                              anchor="nw")
        self.right.bind("<Configure>", self._on_right_resize)
        self._right_canvas.bind("<Configure>", self._on_right_resize)
        self.right_outer.bind("<Enter>", lambda _e: self._wheel_on(True))
        self.right_outer.bind("<Leave>", lambda _e: self._wheel_on(False))
        inner = tk.Frame(self.right, bg=SOFT)
        inner.pack(fill="both", expand=True, padx=18, pady=14)

        ttk.Label(inner, text="Settings", style="Section.TLabel").pack(anchor="w")

        ttk.Label(inner, text="Compression", style="CardMuted.TLabel").pack(anchor="w", pady=(10, 2))
        self.compression_var = tk.StringVar(value=COMPRESSION_CHOICES[0][0])
        ttk.Combobox(inner, textvariable=self.compression_var, state="readonly",
                     values=[label for label, _ in COMPRESSION_CHOICES], width=34).pack(anchor="w")
        ttk.Label(inner, text="Original keeps the look of your photo. Lower = smaller file.",
                  style="CardMuted.TLabel", wraplength=290).pack(anchor="w", pady=(2, 4))

        ttk.Label(inner, text="Size", style="CardMuted.TLabel").pack(anchor="w", pady=(8, 2))
        self.size_var = tk.StringVar(value=SIZE_CHOICES[0][0])
        ttk.Combobox(inner, textvariable=self.size_var, state="readonly",
                     values=[label for label, _ in SIZE_CHOICES], width=34).pack(anchor="w")

        self.keep_info_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(inner, text="Keep camera info (date, camera, location)",
                        variable=self.keep_info_var).pack(anchor="w", pady=(10, 0))
        ttk.Label(inner, text="Off = smaller file and no location info shared.",
                  style="CardMuted.TLabel").pack(anchor="w")

        ttk.Label(inner, text="Save compressed photos in", style="CardMuted.TLabel").pack(
            anchor="w", pady=(14, 2))
        self.output_var = tk.StringVar(value="")
        out_row = tk.Frame(inner, bg=SOFT)
        out_row.pack(fill="x")
        ttk.Entry(out_row, textvariable=self.output_var, width=22).pack(side="left", fill="x",
                                                                       expand=True)
        ttk.Button(out_row, text="Browse...", command=self.choose_output).pack(side="left",
                                                                               padx=(6, 0))
        ttk.Label(inner, text="A new folder named iDeaMarket_Compressed_(today's date) "
                              "is created here.", style="CardMuted.TLabel",
                  wraplength=290).pack(anchor="w", pady=(4, 0))

        self._relayout()

    def _on_right_resize(self, _event=None):
        canvas = self._right_canvas
        canvas.itemconfigure(self._right_window, width=canvas.winfo_width())
        canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), self.right.winfo_reqheight()))
        needs = self.right.winfo_reqheight() > canvas.winfo_height() + 2
        if needs and not self._right_scroll.winfo_ismapped():
            self._right_scroll.pack(side="right", fill="y")
        elif not needs and self._right_scroll.winfo_ismapped():
            self._right_scroll.pack_forget()

    def _wheel_on(self, active: bool):
        if active:
            self.bind_all("<MouseWheel>", self._on_wheel)
            self.bind_all("<Button-4>", self._on_wheel)
            self.bind_all("<Button-5>", self._on_wheel)
        else:
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.unbind_all(seq)

    def _on_wheel(self, event):
        if event.num == 4:
            step = -1
        elif event.num == 5:
            step = 1
        else:
            step = -1 if event.delta > 0 else 1  # Windows: 120 per notch
        self._right_canvas.yview_scroll(step, "units")

    def _relayout(self, _event=None):
        """Side by side on wide windows, settings underneath on narrow ones."""
        wide = self.body.winfo_width() >= WIDE_LAYOUT_MIN_WIDTH
        if wide == self._wide:
            return
        self._wide = wide
        self.left.grid_forget()
        self.right_outer.grid_forget()
        if wide:
            self.left.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
            self.right_outer.grid(row=0, column=1, sticky="nsew")
            self.body.columnconfigure(0, weight=1, minsize=0)
            self.body.columnconfigure(1, weight=0, minsize=330)
            self.body.rowconfigure(0, weight=1)
            self.body.rowconfigure(1, weight=0)
        else:
            self.left.grid(row=0, column=0, sticky="nsew")
            self.right_outer.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
            self.body.columnconfigure(0, weight=1)
            self.body.columnconfigure(1, weight=0, minsize=0)
            self.body.rowconfigure(0, weight=3)
            self.body.rowconfigure(1, weight=2)

    # ---- photo list -----------------------------------------------------------
    def add_photos(self):
        paths = filedialog.askopenfilenames(title="Choose photos", filetypes=FILE_TYPES)
        if paths:
            self._add_paths(list(paths))

    def add_folder(self):
        folder = filedialog.askdirectory(title="Choose a folder with photos")
        if folder:
            self._add_paths([folder])

    def _add_paths(self, raw_paths):
        new_files = collect_images(raw_paths)
        existing = {str(p) for p in self.files}
        added = 0
        for p in new_files:
            if str(p) in existing:
                continue
            try:
                size_text = human_size(p.stat().st_size)
            except OSError:
                size_text = "?"
            iid = f"photo{self._next_iid}"
            self._next_iid += 1
            self.files.append(p)
            self._iid_of[str(p)] = iid
            self._path_of[iid] = p
            self.tree.insert("", "end", iid=iid, values=(p.name, size_text, "", "", "Ready"))
            added += 1
        if not self.output_root and self.files:
            self.output_root = str(self.files[0].parent)
            self.output_var.set(self.output_root)
        if added == 0 and raw_paths:
            messagebox.showinfo("No photos found",
                                "No new supported photos were found.\n\n"
                                "Supported: JPG, PNG, WEBP, BMP, TIFF and iPhone HEIC.")
        self._update_status(f"{len(self.files)} photo(s) ready to compress.")
        self._refresh_buttons()

    def remove_selected(self):
        if self.running:
            return
        for iid in self.tree.selection():
            path = self._path_of.pop(iid, None)
            if path is not None:
                self._iid_of.pop(str(path), None)
                self.files = [p for p in self.files if str(p) != str(path)]
            self.tree.delete(iid)
        self._update_status(f"{len(self.files)} photo(s) ready to compress.")
        self._refresh_buttons()

    def clear_all(self):
        if self.running:
            return
        self.tree.delete(*self.tree.get_children())
        self.files = []
        self._iid_of.clear()
        self._path_of.clear()
        self.summary_var.set("")
        self.progress.set(0, PROGRESS_COLORS[0], "")
        self._update_status("Add photos to begin.")
        self._refresh_buttons()

    def choose_output(self):
        folder = filedialog.askdirectory(title="Choose where to save the compressed photos")
        if folder:
            self.output_root = folder
            self.output_var.set(folder)

    # ---- running ----------------------------------------------------------------
    def _current_options(self) -> Options:
        quality = dict(COMPRESSION_CHOICES)[self.compression_var.get()]
        spec = dict(SIZE_CHOICES)[self.size_var.get()]
        max_side = fit_box = crop_box = None
        if spec and spec[0] == "max":
            max_side = spec[1]
        elif spec and spec[0] == "fit":
            fit_box = (spec[1], spec[2])
        elif spec and spec[0] == "crop":
            crop_box = (spec[1], spec[2])
        return Options(
            quality=quality,
            keep_photo_info=bool(self.keep_info_var.get()),
            max_side=max_side,
            fit_box=fit_box,
            crop_box=crop_box,
            output_root=self.output_root or None,
        )

    def start(self):
        if self.running or not self.files:
            return
        root = self.output_var.get().strip() or self.output_root
        if not root or not os.path.isdir(root):
            messagebox.showwarning("Choose a folder",
                                   "Please choose a folder to save the compressed photos in.")
            return
        self.output_root = root
        opts = self._current_options()
        files = list(self.files)

        self.running = True
        self.cancel_event.clear()
        self.summary_var.set("")
        self.progress.set(0, PROGRESS_COLORS[0], "0%")
        for iid in self.tree.get_children():
            self.tree.set(iid, "after", "")
            self.tree.set(iid, "saved", "")
            self.tree.set(iid, "status", "Waiting")
            self.tree.item(iid, tags=())
        self._refresh_buttons()
        self._update_status(f"Starting - {len(files)} photo(s)...")

        def work():
            try:
                summary = run_batch(
                    files, opts,
                    progress=lambda i, n, r: self.msg_queue.put(("progress", i, n, r)),
                    should_cancel=self.cancel_event.is_set,
                )
                self.msg_queue.put(("done", summary))
            except Exception:
                self.msg_queue.put(("crash", traceback.format_exc()))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def cancel(self):
        if self.running:
            self.cancel_event.set()
            self._update_status("Stopping after the current photo...")

    def _poll_queue(self):
        try:
            while True:
                msg = self.msg_queue.get_nowait()
                kind = msg[0]
                if kind == "progress":
                    _, i, n, res = msg
                    self._on_progress(i, n, res)
                elif kind == "done":
                    self._on_done(msg[1])
                elif kind == "crash":
                    self._on_crash(msg[1])
        except queue.Empty:
            pass
        self.after(120, self._poll_queue)

    def _on_progress(self, index, total, res: FileResult):
        iid = self._iid_of.get(res.source)
        if iid and self.tree.exists(iid):
            self.tree.set(iid, "before", human_size(res.before))
            if res.status == "failed":
                self.tree.set(iid, "after", "")
                self.tree.set(iid, "saved", "")
                self.tree.set(iid, "status", "Failed - " + res.message[:70])
                self.tree.item(iid, tags=("failed",))
            else:
                self.tree.set(iid, "after", human_size(res.after))
                self.tree.set(iid, "saved", f"{res.saved_percent:.0f}%")
                if res.status == "done":
                    self.tree.set(iid, "status", "Done")
                    self.tree.item(iid, tags=("done",))
                else:
                    self.tree.set(iid, "status", "Kept original (already optimised)")
                    self.tree.item(iid, tags=("kept",))
            self.tree.see(iid)

        # the colour changes for every photo; the label shows the percentage
        percent = round(index * 100 / total)
        color = PROGRESS_COLORS[(index - 1) % len(PROGRESS_COLORS)]
        self.progress.set(index / total, color, f"{percent}%   ({index} of {total})")
        if index < total:
            next_name = self.files[index].name if index < len(self.files) else ""
            self._update_status(f"Compressing: {next_name}")
        else:
            self._update_status("Finishing up...")

    def _on_done(self, summary: eng.BatchSummary):
        self.running = False
        self._refresh_buttons()
        failed = [r for r in summary.results if r.status == "failed"]
        done = len(summary.results) - len(failed)
        if summary.output_folder:
            self.last_output_folder = summary.output_folder
        if not summary.output_folder and failed:
            play_done_sound(self)
            messagebox.showerror("Could not save",
                                 "The output folder could not be created:\n\n" + failed[0].message)
            self._update_status("Nothing was saved. Please choose another folder.")
            return

        if summary.cancelled:
            self.progress.set(len(summary.results) / max(1, len(self.files)), BRAND_RED,
                              "Stopped")
        else:
            self.progress.set(1.0, OK_GREEN, "100%   Done!")
        self.summary_var.set(summary_line(summary) if done else "")
        stop_note = " Stopped early." if summary.cancelled else ""
        fail_note = f" {len(failed)} could not be processed." if failed else ""
        self._update_status(f"Finished: {done} photo(s) saved in a new folder.{stop_note}"
                            f"{fail_note}")

        play_done_sound(self)
        if done and not summary.cancelled:
            answer = messagebox.askyesno(
                "All done",
                f"{done} photo(s) compressed.\n"
                f"{human_size(summary.total_before)} -> {human_size(summary.total_after)}\n"
                f"{summary_line(summary)}\n\n"
                f"Saved in:\n{summary.output_folder}\n\nOpen the folder now?")
            if answer:
                open_folder(summary.output_folder)

    def _on_crash(self, details: str):
        self.running = False
        self._refresh_buttons()
        log_error(details)
        messagebox.showerror("Something went wrong",
                             "Sorry, something unexpected happened.\n\n"
                             f"Details were saved to:\n{_log_location()[1]}")
        self._update_status("Stopped due to an error. Your original photos were not changed.")

    def report_callback_exception(self, exc_type, exc_value, exc_tb):
        """Tk calls this for any error inside a button or menu action."""
        log_error("".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
        try:
            messagebox.showerror(
                "Something went wrong",
                f"{exc_type.__name__}: {exc_value}\n\nDetails were saved to:\n"
                f"{_log_location()[1]}")
        except Exception:
            pass

    def open_output(self):
        folder = self.last_output_folder or self.output_var.get().strip() or self.output_root
        if folder and os.path.isdir(folder):
            open_folder(folder)
        else:
            messagebox.showinfo("No folder yet", "Compress some photos first.")

    # ---- small helpers ------------------------------------------------------------
    def _update_status(self, text: str):
        self.status_var.set(text)

    def _refresh_buttons(self):
        has_files = bool(self.files)
        self.start_btn.state(["!disabled"] if (has_files and not self.running) else ["disabled"])
        self.cancel_btn.state(["!disabled"] if self.running else ["disabled"])
        self.open_btn.state(["!disabled"] if self.last_output_folder else ["disabled"])
        if has_files:
            self.empty_label.pack_forget()
        else:
            self.empty_label.pack(pady=(6, 0), anchor="w")

    # ---- about ----------------------------------------------------------------------
    def show_about(self):
        win = tk.Toplevel(self)
        win.title("About iDeaMarket Photo Shrinker")
        win.configure(bg=WHITE)
        win.resizable(False, False)
        win.transient(self)

        stripe = tk.Canvas(win, height=6, bg=WHITE, highlightthickness=0, bd=0)
        stripe.pack(fill="x")

        def draw_stripe(_e=None):
            stripe.delete("all")
            w = max(1, stripe.winfo_width())
            cols = [BRAND_RED, BRAND_GOLD, BRAND_GREEN, BRAND_BLUE]
            step = w / len(cols)
            for i, col in enumerate(cols):
                stripe.create_rectangle(i * step, 0, (i + 1) * step + 1, 6, fill=col, outline=col)
        stripe.bind("<Configure>", draw_stripe)

        body = tk.Frame(win, bg=WHITE)
        body.pack(padx=28, pady=18)

        top = tk.Frame(body, bg=WHITE)
        top.pack(anchor="w")
        logo = self._photo("logo_full", 96)
        if logo:
            tk.Label(top, image=logo, bg=WHITE, bd=0).pack(side="left", padx=(0, 16))
        titles = tk.Frame(top, bg=WHITE)
        titles.pack(side="left")
        tk.Label(titles, text=eng.APP_NAME, bg=WHITE, fg=BRAND_RED,
                 font=("Segoe UI Semibold", 16)).pack(anchor="w")
        tk.Label(titles, text=f"Version {eng.__version__}", bg=WHITE, fg=MUTED,
                 font=("Segoe UI", 9)).pack(anchor="w")
        tk.Label(titles, text="Powered by iDeaMarket", bg=WHITE, fg=INK,
                 font=("Segoe UI Semibold", 10)).pack(anchor="w", pady=(4, 0))

        about = tk.Frame(body, bg=WHITE)
        about.pack(anchor="w", pady=(16, 14))
        tk.Label(about, text="About us", bg=WHITE, fg=BRAND_RED,
                 font=("Segoe UI Semibold", 11)).pack(anchor="w")
        tk.Label(about, bg=WHITE, fg=INK, font=("Segoe UI", 10), justify="left", wraplength=500,
                 text=("iDeaMarket creates simple, free tools that help people get more done. "
                       "This app is free for everyone.")).pack(anchor="w", pady=(2, 10))
        tk.Label(about, text="Why compress your website images?", bg=WHITE, fg=BRAND_RED,
                 font=("Segoe UI Semibold", 11)).pack(anchor="w")
        for line in ("Pages load faster, so visitors stay longer",
                     "Less bandwidth used, so your hosting costs less",
                     "A better experience on phones and slow connections",
                     "Helps your search ranking (SEO)"):
            tk.Label(about, text="\u2022  " + line, bg=WHITE, fg=INK,
                     font=("Segoe UI", 10)).pack(anchor="w", padx=(6, 0))
        tk.Label(about, bg=WHITE, fg=MUTED, font=("Segoe UI", 9), justify="left", wraplength=500,
                 text=("Everything runs on your own computer - no internet needed to compress, "
                       "and your photos are never uploaded anywhere.")).pack(anchor="w", pady=(10, 0))

        tk.Label(body, text="Follow iDeaMarket", bg=WHITE, fg=INK,
                 font=("Segoe UI Semibold", 11)).pack(anchor="w")
        social = tk.Frame(body, bg=WHITE)
        social.pack(anchor="w", pady=(8, 14))
        for img_name, url in (("whatsapp", WHATSAPP_URL), ("facebook", FACEBOOK_URL)):
            col = tk.Frame(social, bg=WHITE, cursor="hand2")
            col.pack(side="left", padx=(0, 26))
            big = self._photo(img_name, 60)
            icon = tk.Label(col, image=big, bg=WHITE, bd=0, cursor="hand2")
            icon.pack()
            icon.bind("<Button-1>", lambda _e, u=url: open_link(win, u))
            col.bind("<Button-1>", lambda _e, u=url: open_link(win, u))

        flags = tk.Frame(body, bg=WHITE)
        flags.pack(anchor="w", pady=(0, 16))
        tk.Label(flags, text="Made with love in", bg=WHITE, fg=INK,
                 font=("Segoe UI", 11)).pack(side="left")
        za = self._photo("flag_south_africa", 28)
        if za:
            tk.Label(flags, image=za, bg=WHITE, bd=0).pack(side="left", padx=(8, 6))
        tk.Label(flags, text="and", bg=WHITE, fg=INK,
                 font=("Segoe UI", 11)).pack(side="left")
        lk = self._photo("flag_sri_lanka", 28)
        if lk:
            tk.Label(flags, image=lk, bg=WHITE, bd=0).pack(side="left", padx=(8, 6))

        ttk.Button(body, text="Close", command=win.destroy).pack(anchor="e")

        win.update_idletasks()
        x = self.winfo_rootx() + max(0, (self.winfo_width() - win.winfo_width()) // 2)
        y = self.winfo_rooty() + max(0, (self.winfo_height() - win.winfo_height()) // 3)
        win.geometry(f"+{x}+{y}")


def _enable_sharp_text_on_windows():
    if sys.platform.startswith("win"):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # crisp text on high-DPI screens
        except Exception:
            pass


def main():
    _enable_sharp_text_on_windows()

    def _unhandled(exc_type, exc_value, exc_tb):
        log_error("".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
    sys.excepthook = _unhandled

    app = PhotoShrinkerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
