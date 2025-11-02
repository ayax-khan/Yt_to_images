import os
import re
import sys
import threading
import time
import tempfile
import shutil
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# External libs (lazy-imported in functions to speed up app start)

APP_TITLE = "YouTube Video → Images"
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUT = BASE_DIR / "outputs"
DEFAULT_OUT.mkdir(parents=True, exist_ok=True)

SAFE_CHARS_RE = re.compile(r"[^A-Za-z0-9._ -]+")

def safe_name(name: str) -> str:
    return SAFE_CHARS_RE.sub("_", name).strip("._ ") or "video"


def download_video(url: str, temp_dir: Path, progress_hook=None) -> tuple[Path, dict]:
    # Lazy import to speed initial GUI load
    from yt_dlp import YoutubeDL  # type: ignore

    outtmpl = str(temp_dir / "download.%(ext)s")
    hooks = []
    if progress_hook is not None:
        hooks.append(progress_hook)
    ydl_opts = {
        "outtmpl": outtmpl,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": hooks,
        # Prefer progressive MP4 to avoid ffmpeg merging where possible
        "format": "best[ext=mp4][acodec!=none][vcodec!=none]/best[acodec!=none][vcodec!=none]/best",
    }
    with YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)

    # Find the downloaded file (download.*)
    files = list(temp_dir.glob("download.*"))
    if not files:
        # fallback: pick any single file in temp_dir
        files = [p for p in temp_dir.iterdir() if p.is_file()]
    if not files:
        raise RuntimeError("Download failed: no file produced")
    return files[0], info


def extract_frames(video_path: Path, out_dir: Path, every_seconds: float, progress_cb=None) -> int:
    # Lazy import to speed initial GUI load
    import cv2  # type: ignore
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError("Unable to open downloaded video")

    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

    if fps <= 0:
        # Fallback if FPS is unknown: sample by timestamps
        every_ms = max(1, int(every_seconds * 1000))
        saved = 0
        last_saved_ms = -every_ms
        idx = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            msec = cap.get(cv2.CAP_PROP_POS_MSEC)
            if msec - last_saved_ms >= every_ms:
                cv2.imwrite(str(out_dir / f"frame_{idx:06d}.jpg"), frame)
                last_saved_ms = msec
                saved += 1
                if progress_cb:
                    progress_cb(min(idx + 1, total_frames), total_frames)
            idx += 1
        cap.release()
        return saved

    # Use frame-step based on FPS
    step = max(1, int(round(fps * max(0.1, float(every_seconds)))))
    frame_idx = 0
    saved = 0

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if frame_idx % step == 0:
            cv2.imwrite(str(out_dir / f"frame_{frame_idx:06d}.jpg"), frame)
            saved += 1
        frame_idx += 1
        if progress_cb:
            progress_cb(min(frame_idx, total_frames), total_frames)

    cap.release()
    return saved


def fmt_size(num: float) -> str:
    try:
        num = float(num)
    except Exception:
        return "0 B/s"
    units = ["B", "KB", "MB", "GB", "TB"]
    i = 0
    while num >= 1024 and i < len(units) - 1:
        num /= 1024.0
        i += 1
    return f"{num:.1f} {units[i]}"


def fmt_speed(speed: float) -> str:
    if not speed or speed <= 0:
        return "? B/s"
    return f"{fmt_size(speed)}/s"


def fmt_eta(seconds: float | int) -> str:
    try:
        seconds = int(seconds)
    except Exception:
        return "?s"
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:d}:{s:02d}"


# --- UI helpers for color + animation ---------------------------------------

def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = (h or "#000000").lstrip('#')
    if len(h) == 3:
        h = ''.join(ch * 2 for ch in h)
    try:
        return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except Exception:
        return (0, 0, 0)


def rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = [max(0, min(255, int(v))) for v in rgb]
    return f"#{r:02x}{g:02x}{b:02x}"


def mix_hex(a: str, b: str, t: float) -> str:
    ar, ag, ab = hex_to_rgb(a)
    br, bg, bb = hex_to_rgb(b)
    t = max(0.0, min(1.0, float(t)))
    rr = int(ar + (br - ar) * t)
    rg = int(ag + (bg - ag) * t)
    rb = int(ab + (bb - ab) * t)
    return rgb_to_hex((rr, rg, rb))


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title(APP_TITLE)
        root.geometry("760x480")
        root.minsize(680, 420)
        try:
            # Maximize window for better UX
            root.state('zoomed')
        except Exception:
            try:
                root.attributes('-zoomed', True)
            except Exception:
                pass

        # Styling / theme
        self.style = ttk.Style()
        try:
            self.style.theme_use("clam")
        except Exception:
            pass
        self.dark_var = tk.BooleanVar(value=False)
        self.font_base = ("Segoe UI", 10)
        self.font_title = ("Segoe UI Semibold", 14)
        # Anim state containers
        self._anim_styles: dict[ttk.Button, str] = {}
        self._anim_jobs: dict[ttk.Button, str | None] = {}
        self._btn_color: dict[str, str] = {}

        self.apply_theme()

        pad = {"padx": 10, "pady": 8}

        # Top bar
        top = ttk.Frame(root, style="Top.TFrame")
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(0, weight=1)
        ttk.Label(top, text=APP_TITLE, style="Title.TLabel").grid(row=0, column=0, sticky="w", padx=12, pady=10)
        ttk.Checkbutton(top, text="Dark", variable=self.dark_var, command=self.toggle_theme, style="Switch.TCheckbutton").grid(row=0, column=1, sticky="e", padx=12, pady=10)

        # Content area
        content = ttk.Frame(root, padding=(12, 8))
        content.grid(row=1, column=0, sticky="nsew")
        root.grid_rowconfigure(1, weight=1)
        root.grid_columnconfigure(0, weight=1)

        # URL
        ttk.Label(content, text="YouTube URL", style="Label.TLabel").grid(row=0, column=0, sticky="w", **pad)
        self.url_var = tk.StringVar()
        url_entry = ttk.Entry(content, textvariable=self.url_var, style="Entry.TEntry")
        url_entry.grid(row=0, column=1, columnspan=3, sticky="ew", **pad)

        # Interval seconds (with up/down control)
        ttk.Label(content, text="Every N seconds", style="Label.TLabel").grid(row=1, column=0, sticky="w", **pad)
        self.interval_var = tk.StringVar(value="1.0")
        ttk.Spinbox(content, from_=0.1, to=3600, increment=0.1, textvariable=self.interval_var, width=12).grid(row=1, column=1, sticky="w", **pad)

        # Output directory
        ttk.Label(content, text="Output Folder", style="Label.TLabel").grid(row=2, column=0, sticky="w", **pad)
        self.out_var = tk.StringVar(value=str(DEFAULT_OUT))
        out_entry = ttk.Entry(content, textvariable=self.out_var, style="Entry.TEntry")
        out_entry.grid(row=2, column=1, columnspan=2, sticky="ew", **pad)
        self.browse_btn = self.make_primary_button(content, text="Browse", command=self.browse_out)
        self.browse_btn.grid(row=2, column=3, sticky="e", **pad)

        # Options
        self.subfolder_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(content, text="Create subfolder per video", variable=self.subfolder_var).grid(row=3, column=0, columnspan=2, sticky="w", **pad)

        ttk.Separator(content).grid(row=4, column=0, columnspan=4, sticky="ew", pady=(4, 8))

        # Buttons
        self.run_btn = self.make_primary_button(content, text="Generate", command=self.on_generate)
        self.run_btn.grid(row=5, column=0, sticky="w", **pad)
        self.open_btn = ttk.Button(content, text="Open Output", command=self.open_out)
        self.open_btn.grid(row=5, column=1, sticky="w", **pad)

        # Progress
        self.prog = ttk.Progressbar(content, mode="determinate", style="Slim.Horizontal.TProgressbar")
        self.prog.grid(row=6, column=0, columnspan=4, sticky="ew", **pad)
        self.status_var = tk.StringVar(value="Idle")
        ttk.Label(content, textvariable=self.status_var, style="Status.TLabel").grid(row=7, column=0, columnspan=4, sticky="w", **pad)

        content.grid_columnconfigure(1, weight=1)
        content.grid_columnconfigure(2, weight=1)

    def toggle_theme(self):
        self.apply_theme()

    def make_primary_button(self, parent, **kwargs) -> ttk.Button:
        # Create a per-button style so we can animate background independently
        idx = len(self._anim_styles) + 1
        style_name = f"Primary{idx}.TButton"
        base = getattr(self, "palette", {}).get("accent", "#1f4ea8")
        self.style.configure(style_name, background=base, foreground="#ffffff", padding=(14, 8), bordercolor=base)
        btn = ttk.Button(parent, style=style_name, **kwargs)
        self._anim_styles[btn] = style_name
        self._btn_color[style_name] = base

        def on_enter(_):
            self.animate_btn(btn, self.palette["accent_hover"])  # type: ignore[index]
        def on_leave(_):
            self.animate_btn(btn, self.palette["accent"])  # type: ignore[index]
        def on_press(_):
            self.animate_btn(btn, self.palette["accent_active"])  # type: ignore[index]
        def on_release(_):
            self.animate_btn(btn, self.palette["accent_hover"])  # type: ignore[index]

        btn.bind("<Enter>", on_enter)
        btn.bind("<Leave>", on_leave)
        btn.bind("<ButtonPress-1>", on_press)
        btn.bind("<ButtonRelease-1>", on_release)
        return btn

    def animate_btn(self, btn: ttk.Button, target_hex: str, duration_ms: int = 120, steps: int = 6):
        style_name = self._anim_styles.get(btn)
        if not style_name:
            return
        start_hex = self._btn_color.get(style_name, target_hex)
        # Cancel previous job
        job = self._anim_jobs.get(btn)
        if job:
            try:
                self.root.after_cancel(job)  # type: ignore[arg-type]
            except Exception:
                pass
        # Step function
        interval = max(10, int(duration_ms / max(1, steps)))
        t_state = {"i": 0}
        def step():
            i = t_state["i"]
            t = i / float(steps)
            color = mix_hex(start_hex, target_hex, t)
            self.style.configure(style_name, background=color, bordercolor=color)
            self._btn_color[style_name] = color
            t_state["i"] = i + 1
            if t_state["i"] <= steps:
                self._anim_jobs[btn] = self.root.after(interval, step)
            else:
                self.style.configure(style_name, background=target_hex, bordercolor=target_hex)
                self._btn_color[style_name] = target_hex
                self._anim_jobs[btn] = None
        self._anim_jobs[btn] = self.root.after(interval, step)

    def apply_theme(self):
        # Determine palette
        dark = bool(getattr(self, "dark_var", tk.BooleanVar(value=False)).get())
        if dark:
            bg = "#0b1b34"          # deep navy background
            surface = "#0f2747"     # cards/inputs
            text = "#e6edf3"
            subtext = "#aab6c3"
            accent = "#2b6cb0"      # primary blue
            border = "#1c355f"
        else:
            bg = "#f7f9fc"          # near white
            surface = "#ffffff"
            text = "#0f172a"
            subtext = "#475569"
            accent = "#1f4ea8"      # navy primary
            border = "#dbe2ef"

        # Derived accents for hover/active
        accent_hover = mix_hex(accent, "#ffffff", 0.12)
        accent_active = mix_hex(accent, "#000000", 0.18)
        self.palette = {
            "bg": bg,
            "surface": surface,
            "text": text,
            "subtext": subtext,
            "accent": accent,
            "accent_hover": accent_hover,
            "accent_active": accent_active,
            "border": border,
        }

        # Root bg
        try:
            self.root.configure(bg=bg)
        except Exception:
            pass

        s = self.style
        # Base styles
        s.configure("TFrame", background=bg)
        s.configure("Top.TFrame", background=accent)
        s.configure("TLabel", background=bg, foreground=text, font=self.font_base)
        s.configure("Label.TLabel", background=bg, foreground=text, font=self.font_base)
        s.configure("Title.TLabel", background=accent, foreground="#ffffff", font=self.font_title)
        s.configure("Status.TLabel", background=bg, foreground=subtext, font=self.font_base)
        s.configure("TCheckbutton", background=bg, foreground=text, font=self.font_base)
        s.configure("Switch.TCheckbutton", background=accent, foreground="#ffffff", font=self.font_base)
        s.configure("Entry.TEntry", fieldbackground=surface, foreground=text, bordercolor=border)
        s.map("Entry.TEntry", fieldbackground=[("disabled", surface)], foreground=[("disabled", subtext)])

        # Buttons
        s.configure("TButton", padding=(12, 6), font=self.font_base)
        s.configure("Primary.TButton", background=accent, foreground="#ffffff", bordercolor=accent, focusthickness=1, focuscolor=border)
        s.map("Primary.TButton",
               background=[("active", accent_active), ("pressed", accent_active)],
               foreground=[("disabled", "#cccccc")])

        # Update any per-button styles to new palette
        for btn, style_name in list(getattr(self, "_anim_styles", {}).items()):
            s.configure(style_name, background=accent, foreground="#ffffff", bordercolor=accent)
            self._btn_color[style_name] = accent

        # Progressbar
        s.configure("Slim.Horizontal.TProgressbar", background=accent, troughcolor=surface, thickness=8, bordercolor=border)
    def browse_out(self):
        d = filedialog.askdirectory(initialdir=self.out_var.get() or str(DEFAULT_OUT))
        if d:
            self.out_var.set(d)

    def open_out(self):
        out = Path(self.out_var.get() or DEFAULT_OUT)
        out.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(out))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                import subprocess
                subprocess.run(["open", str(out)], check=False)
            else:
                import subprocess
                subprocess.run(["xdg-open", str(out)], check=False)
        except Exception:
            pass

    def on_generate(self):
        url = (self.url_var.get() or "").strip()
        if not url:
            messagebox.showwarning(APP_TITLE, "Please enter a YouTube URL.")
            return
        try:
            every = float(self.interval_var.get().strip())
            if every <= 0:
                raise ValueError
        except Exception:
            messagebox.showwarning(APP_TITLE, "Enter a valid number of seconds (e.g., 0.5, 1, 2.5).")
            return
        out_base = Path(self.out_var.get() or DEFAULT_OUT)
        out_base.mkdir(parents=True, exist_ok=True)

        # Run in background thread
        self.run_btn.config(state=tk.DISABLED)
        self.status_var.set("Downloading…")
        self.prog.config(value=0, maximum=100)

        def worker():
            temp_dir = Path(tempfile.mkdtemp(prefix="yt_frames_"))
            try:
                # Download progress hook
                def ytdlp_hook(d):
                    try:
                        if d.get('status') == 'downloading':
                            downloaded = d.get('downloaded_bytes') or 0
                            total = d.get('total_bytes') or d.get('total_bytes_estimate') or 0
                            speed = d.get('speed') or 0
                            eta = d.get('eta')
                            pct = int(downloaded / total * 100) if total else 0
                            status = f"Downloading… {pct}% at {fmt_speed(speed)}"
                            if eta is not None:
                                status += f" (ETA {fmt_eta(eta)})"
                            self.root.after(0, lambda: self.update_progress(pct, status))
                        elif d.get('status') == 'finished':
                            self.root.after(0, lambda: self.update_progress(100, "Download complete. Processing…"))
                    except Exception:
                        pass

                video_path, info = download_video(url, temp_dir, progress_hook=ytdlp_hook)
                title = safe_name(info.get("title") or "video")
                if self.subfolder_var.get():
                    dest = out_base / f"{title}_{int(time.time())}"
                else:
                    dest = out_base
                dest.mkdir(parents=True, exist_ok=True)

                # Setup progress using total frames if available
                def prog_cb(done, total):
                    try:
                        total = total or 1
                        pct = int(done / total * 100)
                        self.root.after(0, lambda: self.update_progress(pct, f"Extracting frames… {pct}%"))
                    except Exception:
                        pass

                self.root.after(0, lambda: self.update_progress(0, "Extracting frames…"))
                saved = extract_frames(video_path, dest, every_seconds=every, progress_cb=prog_cb)

                self.root.after(0, lambda: self.finish_ok(dest, saved))
            except Exception as e:
                self.root.after(0, lambda: self.finish_err(e))
            finally:
                shutil.rmtree(temp_dir, ignore_errors=True)

        threading.Thread(target=worker, daemon=True).start()

    def update_progress(self, value: int, status: str):
        self.prog.config(value=max(0, min(100, value)))
        self.status_var.set(status)

    def finish_ok(self, dest: Path, saved: int):
        self.run_btn.config(state=tk.NORMAL)
        self.update_progress(100, f"Done. Saved {saved} images → {dest}")
        messagebox.showinfo(APP_TITLE, f"Saved {saved} images to:\n{dest}")

    def finish_err(self, err: Exception):
        self.run_btn.config(state=tk.NORMAL)
        self.update_progress(0, "Idle")
        messagebox.showerror(APP_TITLE, f"Error: {err}")


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
