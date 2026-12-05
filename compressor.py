"""
iDeaMarket Photo Shrinker - compression engine.

This module has NO user-interface code, so it can be tested on its own.

Quality rules (so the output looks the same, but the file is smaller):
  * JPEG: re-encoded with optimized Huffman tables + progressive layout.
    The quality never goes ABOVE the quality the original was saved with.
    (Re-saving a JPEG at a higher quality than it already has only makes
    the file bigger and adds no detail, so we avoid it.)
  * PNG: re-encoded losslessly with maximum compression (pixels unchanged).
  * WEBP: re-encoded at the chosen quality.
  * BMP is converted to PNG (lossless, far smaller). TIFF stays TIFF (lossless LZW).
  * The colour profile (ICC) is always kept so colours do not shift.
  * If the new file would NOT be smaller, the ORIGINAL file is copied unchanged.
    So a file never gets bigger.
  * Original files are never modified.
"""

from __future__ import annotations

import datetime as _dt
import io
import os
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

from PIL import Image, ImageOps, JpegImagePlugin

# iPhone photos are HEIC by default. pillow-heif adds support for them.
try:
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIF_AVAILABLE = True
except Exception:  # missing or failed to load: HEIC files get a clear message
    HEIF_AVAILABLE = False

__version__ = "1.3.0"
APP_NAME = "iDeaMarket Photo Shrinker"

HEIC_EXTENSIONS = {".heic", ".heif"}
SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"} | HEIC_EXTENSIONS

# Modes that PNG/TIFF can store without losing any pixel value.
LOSSLESS_MODES = ("1", "L", "LA", "P", "RGB", "RGBA", "I;16")

# Standard JPEG luminance quantisation table (ITU-T T.81, Annex K), natural order.
_STD_LUMA = [
    16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55,
    14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51, 87, 80, 62,
    18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
    49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99,
]


@dataclass
class Options:
    # None = SAME QUALITY as the original (default, visually identical).
    # A number (60..100) = smaller file, quality set by you (JPEG / WEBP).
    quality: Optional[int] = None
    keep_photo_info: bool = False  # keep camera info (EXIF, incl. GPS location)
    max_side: Optional[int] = None  # e.g. 1920 -> longest side at most 1920 px
    fit_box: Optional[tuple] = None   # (w, h): shrink to FIT inside, shape kept, never enlarged
    crop_box: Optional[tuple] = None  # (w, h): exact size, cropped from the centre, never enlarged
    output_root: Optional[str] = None  # folder to create the output folder in


@dataclass
class FileResult:
    source: str
    name: str
    before: int = 0
    after: int = 0
    output: str = ""
    status: str = "pending"   # "done", "kept_original", "failed", "skipped"
    message: str = ""

    @property
    def saved_percent(self) -> float:
        if self.before <= 0 or self.status == "failed":
            return 0.0
        return max(0.0, (self.before - self.after) * 100.0 / self.before)


@dataclass
class BatchSummary:
    output_folder: str = ""
    results: List[FileResult] = field(default_factory=list)
    cancelled: bool = False

    @property
    def total_before(self) -> int:
        return sum(r.before for r in self.results if r.status != "failed")

    @property
    def total_after(self) -> int:
        return sum(r.after for r in self.results if r.status != "failed")

    @property
    def saved_percent(self) -> float:
        if self.total_before <= 0:
            return 0.0
        return (self.total_before - self.total_after) * 100.0 / self.total_before


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def human_size(num_bytes: int) -> str:
    """Return a friendly size string such as '2.4 MB'."""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"  # pragma: no cover


def is_supported(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED_EXTENSIONS


def estimate_jpeg_quality(img: Image.Image) -> Optional[int]:
    """Guess the quality a JPEG was saved with, from its quantisation table.

    Returns None if the image has no JPEG quantisation table.
    """
    tables = getattr(img, "quantization", None)
    if not tables or 0 not in tables:
        return None
    actual = list(tables[0])
    if len(actual) != 64:
        return None
    best_q, best_err = 75, None
    for q in range(1, 101):
        scale = 5000 // q if q < 50 else 200 - 2 * q
        table = [min(255, max(1, (v * scale + 50) // 100)) for v in _STD_LUMA]
        err = sum(abs(a - b) for a, b in zip(actual, table))
        if best_err is None or err < best_err:
            best_q, best_err = q, err
    return best_q


def _lossless_mode(img: Image.Image) -> Image.Image:
    """Return img in a mode PNG/TIFF can store exactly (16-bit grey stays 16-bit)."""
    if img.mode in LOSSLESS_MODES:
        return img
    if img.mode in ("I", "I;16L", "I;16B"):
        return img.convert("I;16")  # 16-bit grey: keeps the full 16-bit range
    return img.convert("RGBA")


def _flatten_to_rgb(img: Image.Image) -> Image.Image:
    """Return an RGB copy. Transparent areas become white."""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[3])
        return background
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def _encode(img: Image.Image, ext: str, quality: int, icc: Optional[bytes],
            exif: Optional[bytes], subsampling: int = 2) -> tuple[bytes, str]:
    """Encode an image to bytes. Returns (data, output_extension)."""
    buf = io.BytesIO()
    kwargs = {}
    if icc:
        kwargs["icc_profile"] = icc

    if ext in (".jpg", ".jpeg"):
        rgb = _flatten_to_rgb(img) if img.mode not in ("L",) else img
        if rgb.mode not in ("RGB", "L"):
            rgb = rgb.convert("RGB")
        if exif:
            kwargs["exif"] = exif
        rgb.save(buf, format="JPEG", quality=quality, optimize=True,
                 progressive=True, subsampling=subsampling, **kwargs)
        return buf.getvalue(), ".jpg" if ext != ".jpeg" else ".jpeg"

    if ext == ".png" or ext == ".bmp":
        out = _lossless_mode(img)
        if exif:
            kwargs["exif"] = exif
        out.save(buf, format="PNG", optimize=True, compress_level=9, **kwargs)
        return buf.getvalue(), ".png"

    if ext == ".webp":
        out = img if img.mode in ("RGB", "RGBA") else img.convert("RGBA")
        if exif:
            kwargs["exif"] = exif
        out.save(buf, format="WEBP", quality=quality, method=6, **kwargs)
        return buf.getvalue(), ".webp"

    if ext in (".tif", ".tiff"):
        out = _lossless_mode(img)
        if exif:
            kwargs["exif"] = exif
        out.save(buf, format="TIFF", compression="tiff_lzw", **kwargs)
        return buf.getvalue(), ".tif" if ext == ".tif" else ".tiff"

    raise ValueError(f"Unsupported file type: {ext}")


def compress_one(source: Path, out_dir: Path, opts: Options) -> FileResult:
    """Compress one image into out_dir. Never raises: errors go in the result."""
    result = FileResult(source=str(source), name=source.name)
    try:
        result.before = source.stat().st_size
        ext = source.suffix.lower()
        is_heic = ext in HEIC_EXTENSIONS
        if is_heic and not HEIF_AVAILABLE:
            raise RuntimeError("HEIC (iPhone) support is not installed. "
                               "Install it with: pip install pillow-heif")
        is_jpeg = ext in (".jpg", ".jpeg")

        with Image.open(source) as opened:
            opened.load()
            src_info = dict(opened.info)
            src_quality = estimate_jpeg_quality(opened) if is_jpeg else None
            src_sampling = JpegImagePlugin.get_sampling(opened) if is_jpeg else -1

            img = ImageOps.exif_transpose(opened)  # apply camera rotation

            # EXIF handling (orientation is already applied, so reset it to 1)
            exif_bytes = None
            if opts.keep_photo_info:
                try:
                    exif_obj = img.getexif()
                    if exif_obj and 0x0112 in exif_obj:
                        exif_obj[0x0112] = 1
                    if exif_obj and len(exif_obj) > 0:
                        exif_bytes = exif_obj.tobytes()
                except Exception:
                    exif_bytes = None

            icc = src_info.get("icc_profile")

            resized = False
            resize_note = ""
            if opts.crop_box:
                bw, bh = opts.crop_box
                if img.width >= bw and img.height >= bh and (img.width, img.height) != (bw, bh):
                    img = ImageOps.fit(img, (bw, bh), Image.LANCZOS, centering=(0.5, 0.5))
                    resized = True
                    resize_note = f", cropped to {bw} x {bh} px"
            else:
                box = opts.fit_box or ((opts.max_side, opts.max_side) if opts.max_side else None)
                if box and (img.width > box[0] or img.height > box[1]):
                    img = img.copy()
                    img.thumbnail(box, Image.LANCZOS)
                    resized = True
                    resize_note = f", resized to fit {box[0]} x {box[1]} px"

            if is_heic:
                # Websites need JPEG, so HEIC is saved as JPEG. Use the highest
                # quality that is not bigger than the HEIC original.
                ladder = [92, 88, 84] if opts.quality is None else [int(opts.quality)]
                for quality in ladder:
                    quality = max(1, min(100, quality))
                    data, out_ext = _encode(img, ".jpg", quality, icc, exif_bytes, 2)
                    if len(data) <= result.before:
                        break
            else:
                if opts.quality is None:
                    # SAME QUALITY: keep the original's own quality and chroma layout.
                    quality = src_quality if src_quality is not None else 92
                    subsampling = src_sampling if src_sampling in (0, 1, 2) else 2
                else:
                    quality = int(opts.quality)
                    if src_quality is not None:
                        quality = min(quality, src_quality)  # never raise above the original
                    subsampling = 2 if quality < 95 else 0   # 4:2:0 is smaller, looks the same
                quality = max(1, min(100, quality))
                data, out_ext = _encode(img, ext, quality, icc, exif_bytes, subsampling)

        # Keep the original if the new file is not smaller (and nothing was resized).
        # HEIC is never kept, because websites cannot use it.
        if not is_heic and not resized and result.before and len(data) >= result.before:
            out_path = _unique_path(out_dir / source.name)
            out_path.write_bytes(source.read_bytes())
            result.after = out_path.stat().st_size
            result.output = str(out_path)
            result.status = "kept_original"
            result.message = "Already optimised - original kept (file was not made bigger)"
            return result

        out_path = _unique_path(out_dir / (source.stem + out_ext))
        tmp_path = out_path.with_name(out_path.name + ".part")
        tmp_path.write_bytes(data)
        os.replace(tmp_path, out_path)

        result.after = out_path.stat().st_size
        result.output = str(out_path)
        result.status = "done"
        if is_heic:
            note = f"HEIC converted to JPEG, quality {quality}"
            if len(data) > result.before:
                note += " (JPEG is larger than the HEIC original)"
        elif out_ext in (".jpg", ".jpeg"):
            note = f"JPEG quality {quality}" + (" (same as original)" if opts.quality is None else "")
        elif out_ext == ".webp":
            note = f"WebP quality {quality}"
        else:
            note = "Lossless (pixels unchanged)"
        if resized:
            note += resize_note
        result.message = note
        return result

    except Exception as exc:  # one bad file must never stop the batch
        result.status = "failed"
        result.message = f"{type(exc).__name__}: {exc}"
        return result


def _unique_path(path: Path) -> Path:
    """Return path, or 'name (2).ext', 'name (3).ext'... if it already exists."""
    if not path.exists():
        return path
    counter = 2
    while True:
        candidate = path.with_name(f"{path.stem} ({counter}){path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def make_output_folder(base: Path, when: Optional[_dt.datetime] = None) -> Path:
    """Create base/iDeaMarket_Compressed_YYYY-MM-DD (adds (2), (3)... if needed)."""
    when = when or _dt.datetime.now()
    stamp = when.strftime("%Y-%m-%d")
    folder = base / f"iDeaMarket_Compressed_{stamp}"
    counter = 2
    while folder.exists():
        folder = base / f"iDeaMarket_Compressed_{stamp} ({counter})"
        counter += 1
    folder.mkdir(parents=True, exist_ok=False)
    return folder


def collect_images(paths: List[str]) -> List[Path]:
    """Expand a mix of files and folders into a sorted list of supported images."""
    found: List[Path] = []
    seen = set()
    for raw in paths:
        p = Path(raw)
        candidates = []
        if p.is_dir():
            candidates = [c for c in p.iterdir() if c.is_file() and is_supported(c)]
        elif p.is_file() and is_supported(p):
            candidates = [p]
        for c in candidates:
            key = str(c.resolve()).lower()
            if key not in seen:
                seen.add(key)
                found.append(c)
    return sorted(found, key=lambda x: x.name.lower())


def run_batch(
    files: List[Path],
    opts: Options,
    progress: Optional[Callable[[int, int, FileResult], None]] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
) -> BatchSummary:
    """Compress many files into one new dated folder. Never raises."""
    summary = BatchSummary()
    if not files:
        return summary

    base = Path(opts.output_root) if opts.output_root else files[0].parent
    try:
        out_dir = make_output_folder(base)
    except Exception as exc:
        # Could not create the folder: report every file as failed.
        for f in files:
            summary.results.append(FileResult(source=str(f), name=f.name, status="failed",
                                              message=f"Cannot create output folder: {exc}"))
        return summary

    summary.output_folder = str(out_dir)
    total = len(files)
    for index, src in enumerate(files, start=1):
        if should_cancel and should_cancel():
            summary.cancelled = True
            break
        res = compress_one(src, out_dir, opts)
        summary.results.append(res)
        if progress:
            progress(index, total, res)

    _write_report(out_dir, summary, opts)
    return summary


def _write_report(out_dir: Path, summary: BatchSummary, opts: Options) -> None:
    """Write a plain-text report in the output folder (never raises)."""
    try:
        lines = [
            f"{APP_NAME} {__version__} - report",
            f"Created: {_dt.datetime.now():%Y-%m-%d %H:%M}",
            f"Quality: {'same as original' if opts.quality is None else opts.quality}",
            f"Longest side limit: {opts.max_side or 'none (original size)'}",
            f"Photo info (EXIF/GPS) kept: {'yes' if opts.keep_photo_info else 'no'}",
            "",
        ]
        for r in summary.results:
            if r.status == "failed":
                lines.append(f"FAILED   {r.name}: {r.message}")
            else:
                lines.append(
                    f"{r.status.upper():14} {r.name}: {human_size(r.before)} -> "
                    f"{human_size(r.after)} ({r.saved_percent:.0f}% smaller)"
                )
        lines += [
            "",
            f"Total: {human_size(summary.total_before)} -> {human_size(summary.total_after)} "
            + (f"({summary.saved_percent:.0f}% smaller)" if summary.total_after <= summary.total_before
               else "(total is bigger - some HEIC photos became JPEG)"),
        ]
        if summary.cancelled:
            lines.append("Note: the batch was cancelled before all files were processed.")
        (out_dir / "iDeaMarket_report.txt").write_text("\n".join(lines), encoding="utf-8")
    except Exception:
        traceback.print_exc()
