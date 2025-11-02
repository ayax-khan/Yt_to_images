# FrameRoar — YouTube Video → Images

Turn any YouTube video into a clean set of thumbnails with a modern desktop UI. Paste a URL, choose the time range and sampling rate, preview a grid of frames, and export in one click.


## Highlights
- Friendly, focused desktop app for frame extraction
- Modern UI with rounded cards, smooth button hover/press animations
- Theme toggle with presets: Light, Dark, Midnight, Warm + custom accent (default saffron #F4A300)
- Choose a time range (From/To) or full video
- Per‑second selector with fine steps (0.1s → 10s)
- Live thumbnail grid (zoomable), multi‑select, batch export
- Progress with ETA, final success dialog with folder shortcuts


## Quick start

Requirements: Python 3.10+ (Windows/macOS/Linux).

```bash
# 1) Create a virtual environment (recommended)
python -m venv .venv

# 2) Activate it
# Windows PowerShell
. .venv\\Scripts\\Activate.ps1
# macOS/Linux
source .venv/bin/activate

# 3) Install dependencies
pip install -r requirements.txt

# 4) Run the app
python app.py
```


## How to use
1. Paste a YouTube URL.
2. (Optional) Click "Detect duration" or set From/To time range manually.
3. Choose sampling rate via the per‑second slider (e.g., 1.0 → 1 frame per second).
4. Click "Generate Thumbnails".
5. Select the frames you need (marquee, Ctrl/Cmd+A, or checkboxes) and "Export Selected".

Output images are saved under `outputs/<video_title>_<timestamp>/frame_XXXXXX.jpg`.


## Themes and customization
- Presets: Light, Dark, Midnight (deep navy), Warm
- Custom accent color (default saffron `#F4A300`)
- Changes apply live; animations are ~120ms for subtle feel


## Notes
- Downloading uses `yt-dlp` and frame extraction uses `opencv-python`.
- Progressive MP4 is preferred to avoid merges; other formats will still work.
- If a video’s FPS is unknown, the app falls back to time‑based sampling.


## Troubleshooting
- If GUI doesn’t appear on Windows, check the taskbar (the window launches maximized).
- If `yt-dlp` fails due to rate‑limits, try again later or provide cookies via `yt-dlp` config.
- For OpenCV errors, ensure your Python and `opencv-python` wheel match your OS/CPU.


## License
MIT
