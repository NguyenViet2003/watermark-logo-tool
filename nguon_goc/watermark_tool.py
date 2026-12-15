# -*- coding: utf-8 -*-
r"""Công cụ XÓA logo / watermark và LẬT – XOAY ảnh — CHỈ MỘT FILE DUY NHẤT.

Cách dùng nhanh nhất:
    Bấm đúp file  Chay_cong_cu.bat   (khuyến nghị — tự kiểm tra thư viện giúp bạn)
    hoặc chạy:    python watermark_tool.py

Dùng dòng lệnh (không bắt buộc):
    python watermark_tool.py remove -i "anh.jpg" --box "77,87,98.5,99.5" --method lama
    python watermark_tool.py flip   -i "D:\anh" --mode ngang

File này gồm 3 phần: LÕI XỬ LÝ → CỬA SỔ XÓA LOGO / LẬT ẢNH → CỬA SỔ CHÍNH.
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Sequence

from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageTk

# Cho phép các phần bên dưới gọi lẫn nhau qua tiền tố ``core.`` như trước đây.
core = sys.modules[__name__]

# Console Windows đôi khi dùng bảng mã cũ -> in tiếng Việt bị lỗi.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass


# ==========================================================================
# PHẦN 1 — LÕI XỬ LÝ (xóa logo)
# ==========================================================================
# -*- coding: utf-8 -*-


IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
}

RESAMPLE = Image.Resampling.LANCZOS

# Bảng tra cho mask nhị phân: giá trị > 60 -> 255 (nhanh hơn hàm lambda từng pixel).
_MASK_LUT = [0] * 61 + [255] * 195

# ---------------------------------------------------------------------------
# Quét file
# ---------------------------------------------------------------------------

def is_image_file(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in IMAGE_EXTENSIONS


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def scan_images(
    folder: str,
    recursive: bool = False,
    exclude_dirs: Sequence[str] = (),
    exclude_files: Sequence[str] = (),
    exclude_patterns: Sequence[str] = (),
    sort: str = "name",
) -> list[str]:
    """Trả về danh sách đường dẫn ảnh (đã sắp xếp) trong folder.

    - ``exclude_files``: bỏ qua các file này (so sánh theo đường dẫn).
    - ``exclude_patterns``: bỏ qua file khớp mẫu ``fnmatch`` trên tên file,
      ví dụ ``["logo_gemini*"]``.
    - ``sort``: ``"name"`` (A → Z), ``"time_desc"`` (mới nhất trước) hoặc
      ``"time_asc"`` (cũ nhất trước) — theo thời gian sửa file (giống Windows).
    """
    folder = os.path.abspath(folder)
    if not os.path.isdir(folder):
        raise NotADirectoryError(f"Không tìm thấy thư mục: {folder}")

    excluded_dirs = {_norm(d) for d in exclude_dirs if d}
    excluded_files = {_norm(f) for f in exclude_files if f}
    patterns = list(exclude_patterns or ())

    def keep(full: str) -> bool:
        if _norm(full) in excluded_files:
            return False
        if patterns:
            name = os.path.basename(full).lower()
            if any(fnmatch.fnmatch(name, p.lower()) for p in patterns):
                return False
        return True

    found: list[str] = []

    if recursive:
        for root, dirs, files in os.walk(folder):
            dirs[:] = sorted(
                d
                for d in dirs
                if not d.startswith(".")
                and _norm(os.path.join(root, d)) not in excluded_dirs
            )
            for name in files:
                full = os.path.join(root, name)
                if is_image_file(full) and keep(full):
                    found.append(full)
    else:
        with os.scandir(folder) as it:
            for entry in it:
                if (
                    entry.is_file()
                    and is_image_file(entry.name)
                    and keep(entry.path)
                ):
                    found.append(entry.path)

    if sort in ("time_desc", "time_asc"):
        def mtime(path: str) -> float:
            try:
                return os.path.getmtime(path)
            except OSError:
                return 0.0

        if sort == "time_desc":
            return sorted(found, key=lambda p: (-mtime(p), os.path.basename(p).lower()))
        return sorted(found, key=lambda p: (mtime(p), os.path.basename(p).lower()))

    return sorted(found, key=lambda p: os.path.relpath(p, folder).lower())


# ---------------------------------------------------------------------------
# Xử lý ảnh
# ---------------------------------------------------------------------------

def load_image(path: str) -> Image.Image:
    """Mở ảnh, áp dụng đúng hướng EXIF và trả về bản copy đã load."""
    with Image.open(path) as im:
        im.load()
        fixed = ImageOps.exif_transpose(im)
        return fixed.copy()


def save_image(image: Image.Image, path: str, jpeg_quality: int = 92) -> None:
    ext = os.path.splitext(path)[1].lower()
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    quality = max(1, min(100, int(jpeg_quality)))

    if ext in (".jpg", ".jpeg"):
        image.convert("RGB").save(
            path, format="JPEG", quality=quality, optimize=True, progressive=True
        )
    elif ext == ".png":
        image.save(path, format="PNG", optimize=True)
    elif ext == ".webp":
        image.save(path, format="WEBP", quality=quality, method=6)
    elif ext in (".tif", ".tiff"):
        image.convert("RGB").save(path, format="TIFF", compression="tiff_lzw")
    elif ext == ".bmp":
        image.convert("RGB").save(path, format="BMP")
    else:
        image.save(path)


# Xóa logo / watermark (inpainting)
# ---------------------------------------------------------------------------

_NOT_LOADED = object()
_CV2_CACHE: object = _NOT_LOADED
_LAMA_CACHE: object = _NOT_LOADED


def get_cv2():
    """Trả về module cv2 nếu có, ngược lại None (fallback PIL)."""
    global _CV2_CACHE
    if _CV2_CACHE is _NOT_LOADED:
        try:
            import cv2 as _cv2
        except Exception:  # noqa: BLE001
            _cv2 = None
        _CV2_CACHE = _cv2
    return _CV2_CACHE


def boxes_to_mask(
    size: tuple[int, int],
    boxes: Sequence[tuple[float, float, float, float]],
    radius: int = 0,
) -> Image.Image:
    """Tạo mask trắng (255) từ các khung chữ nhật.

    ``boxes`` là danh sách ``(x0, y0, x1, y1)`` ở dạng tỉ lệ 0..1 so với
    kích thước ảnh (dễ dùng lại cho nhiều ảnh có độ phân giải khác nhau).
    """
    w, h = size
    mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(mask)
    for x0, y0, x1, y1 in boxes:
        bx0 = max(0, min(w, int(round(min(x0, x1) * w))))
        by0 = max(0, min(h, int(round(min(y0, y1) * h))))
        bx1 = max(0, min(w, int(round(max(x0, x1) * w))))
        by1 = max(0, min(h, int(round(max(y0, y1) * h))))
        if bx1 - bx0 < 2 or by1 - by0 < 2:
            continue
        draw.rectangle([bx0, by0, bx1 - 1, by1 - 1], fill=255)
    if radius > 0:
        mask = mask.filter(ImageFilter.GaussianBlur(radius))
    return mask


def _pil_inpaint(image: Image.Image, mask: Image.Image, radius: int) -> Image.Image:
    """Inpainting thuần Pillow: khuếch tán vùng hỏng từ viền ngoài vào trong."""
    img = image.convert("RGB")
    known = mask.point([255] * 9 + [0] * 247)
    filled = img.copy()
    base = max(8, radius)
    for r in (base * 8, base * 4, base * 2, base):
        blurred = filled.filter(ImageFilter.GaussianBlur(radius=r))
        for _ in range(12):
            filled = Image.composite(img, blurred, known)
            blurred = filled.filter(ImageFilter.GaussianBlur(radius=r))
    return filled


def inpaint_region(
    image: Image.Image,
    mask: Image.Image,
    radius: int | None = None,
    feather: int = 3,
) -> Image.Image:
    """Xóa nội dung nằm trong mask bằng inpainting, liền mạch với xung quanh."""
    img = image.convert("RGB")
    binary = mask.point(_MASK_LUT)
    if radius is None or radius <= 0:
        radius = max(5, min(img.size) // 120)

    cv2_mod = get_cv2()
    if cv2_mod is not None:
        try:
            import numpy as np

            bgr = np.array(img)[:, :, ::-1]
            result_bgr = cv2_mod.inpaint(
                bgr, np.array(binary), inpaintRadius=radius, flags=cv2_mod.INPAINT_TELEA
            )
            result = Image.fromarray(result_bgr[:, :, ::-1].copy())
        except Exception:  # noqa: BLE001
            result = _pil_inpaint(img, binary, radius)
    else:
        result = _pil_inpaint(img, binary, radius)

    if feather > 0:
        soft = binary.filter(ImageFilter.GaussianBlur(feather))
        result = Image.composite(result, img, soft)
    return result


def remove_logos_on_image(
    image: Image.Image,
    boxes: Sequence[tuple[float, float, float, float]],
    radius: int | None = None,
    feather: int = 3,
    method: str = "auto",
) -> Image.Image:
    """Xóa nhiều vùng logo trên ảnh (boxes theo tỉ lệ 0..1).

    ``method``: ``"auto"`` (LaMa nếu có), ``"lama"`` (AI, sạch nhất) hoặc
    ``"fast"`` (inpainting cổ điển, không cần model).
    """
    base = image.convert("RGB")
    mask = boxes_to_mask(base.size, boxes, radius=0)
    if mask.getbbox() is None:
        return base

    use_lama = method in ("auto", "lama") and get_lama() is not None
    if use_lama:
        grown = _grow_mask(mask, max(2, int(min(base.size) * 0.002)))
        return erase_with_lama(base, grown, feather=feather)
    if method == "lama":
        raise RuntimeError(
            "Chưa cài model AI LaMa. Chạy: pip install -r requirements-ai.txt"
        )
    return inpaint_region(base, mask, radius=radius, feather=feather)


def _grow_mask(mask: Image.Image, pixels: int) -> Image.Image:
    """Nới mask thêm vài pixel để xóa luôn viền mờ (halo) của logo."""
    if pixels <= 0:
        return mask
    size = pixels * 2 + 1
    grown = mask
    for _ in range(2):
        grown = grown.filter(ImageFilter.MaxFilter(size if size % 2 else size + 1))
    return grown


def _system_site_packages() -> list[str]:
    """Thư mục thư viện của Python đang cài trên máy (nếu có)."""
    if not getattr(sys, "frozen", False):
        return []
    tag = f"Python{sys.version_info.major}{sys.version_info.minor}"
    ver = f"{sys.version_info.major}.{sys.version_info.minor}"
    local = os.environ.get("LOCALAPPDATA", "")
    roaming = os.environ.get("APPDATA", "")
    programs = os.environ.get("PROGRAMFILES", "")

    installs: list[str] = [
        os.path.join(local, "Programs", "Python", tag),
        os.path.join(programs, tag),
    ]
    try:
        import winreg

        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(
                    root, rf"SOFTWARE\Python\PythonCore\{ver}\InstallPath"
                ) as key:
                    installs.append(winreg.QueryValue(key, None))
            except OSError:
                pass
    except Exception:  # noqa: BLE001
        pass

    found: list[str] = [os.path.join(roaming, "Python", tag, "site-packages")]
    for base in installs:
        if not base:
            continue
        found.extend(
            [
                os.path.join(base, "DLLs"),
                os.path.join(base, "Lib"),
                os.path.join(base, "Lib", "site-packages"),
            ]
        )

    unique: list[str] = []
    for path in found:
        if path and os.path.isdir(path) and path not in unique:
            unique.append(path)
    return unique


def _enable_system_packages() -> None:
    """Bản ``.exe`` không kèm ``torch`` (~5 GB).

    Nếu máy đã cài Python + ``simple-lama-inpainting`` thì nối thêm thư viện
    của máy để dùng được AI LaMa mà không cần file phụ. Thư viện đóng gói sẵn
    vẫn được ưu tiên vì các đường dẫn này chỉ được **nối vào cuối** ``sys.path``.
    """
    for path in reversed(_system_site_packages()):
        if path not in sys.path:
            # Đặt lên trước để các gói con của thư viện chuẩn (vd. unittest.mock)
            # không bị bản rút gọn đóng gói sẵn che mất.
            sys.path.insert(0, path)


_LAMA_LOCK = threading.Lock()


def get_lama():
    """Trả về model LaMa (đã nạp sẵn) nếu cài được, ngược lại None."""
    global _LAMA_CACHE
    if _LAMA_CACHE is _NOT_LOADED:
        with _LAMA_LOCK:
            if _LAMA_CACHE is not _NOT_LOADED:
                return _LAMA_CACHE
            _enable_system_packages()
            try:
                import torch  # noqa: F401
                from simple_lama_inpainting import SimpleLama

                device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
                _LAMA_CACHE = SimpleLama(device=device)
            except Exception:  # noqa: BLE001
                _LAMA_CACHE = None
                if os.environ.get("WM_DEBUG"):
                    import traceback

                    traceback.print_exc()
                    print(f"[WM_DEBUG] sys.path tail: {sys.path[-3:]}", file=sys.stderr)
    return _LAMA_CACHE


def lama_available() -> bool:
    return get_lama() is not None


def lama_installed() -> bool:
    """Chỉ kiểm tra đã cài thư viện AI chưa (không nạp model)."""
    _enable_system_packages()
    try:
        import torch  # noqa: F401
        import simple_lama_inpainting  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _lama_call(lama, image: Image.Image, mask: Image.Image) -> Image.Image:
    """Chạy model LaMa, tắt JIT optimizer.

    TorchScript mặc định chạy ``optimized_execution`` và có thể mất ~20 giây
    để "tối ưu" graph sau vài lần suy luận đầu — tắt đi thì chạy đều ngay.
    """
    import torch

    with torch.jit.optimized_execution(False), torch.inference_mode():
        return lama(image, mask)


def _lama_crop_rect(
    binary: Image.Image, context: float = 0.35, min_side: int = 256
) -> tuple[int, int, int, int] | None:
    """Vùng cắt quanh mask (kèm ngữ cảnh) để chạy AI cho nhanh."""
    bbox = binary.getbbox()
    if bbox is None:
        return None
    w, h = binary.size
    x0, y0, x1, y1 = bbox
    pad = int(max(x1 - x0, y1 - y0) * max(0.0, context))
    bx0, by0 = max(0, x0 - pad), max(0, y0 - pad)
    bx1, by1 = min(w, x1 + pad), min(h, y1 + pad)

    # Bảo đảm vùng cắt đủ lớn và nằm trong ảnh.
    while (bx1 - bx0) < min_side and (bx0 > 0 or bx1 < w):
        if bx0 > 0:
            bx0 -= 1
        if (bx1 - bx0) < min_side and bx1 < w:
            bx1 += 1
    while (by1 - by0) < min_side and (by0 > 0 or by1 < h):
        if by0 > 0:
            by0 -= 1
        if (by1 - by0) < min_side and by1 < h:
            by1 += 1
    return bx0, by0, bx1, by1


def erase_with_lama(
    image: Image.Image,
    mask: Image.Image,
    context: float = 0.35,
    feather: int = 3,
    min_side: int = 256,
    scale: float = 1.0,
) -> Image.Image:
    """Xóa vùng mask bằng model AI LaMa (kiểu generative erase).

    Chỉ chạy trên vùng cắt quanh mask (kèm ngữ cảnh xung quanh) để nhanh và
    giữ chi tiết phần còn lại của ảnh nguyên vẹn. ``scale`` < 1 chạy AI ở độ
    phân giải nhỏ hơn rồi phóng lại — nhanh hơn nhiều, dùng cho video.
    """
    lama = get_lama()
    if lama is None:
        raise RuntimeError(
            "Chưa cài model AI LaMa. Chạy: pip install -r requirements-ai.txt"
        )

    img = image.convert("RGB")
    binary = mask.convert("L").point(_MASK_LUT)
    rect = _lama_crop_rect(binary, context=context, min_side=min_side)
    if rect is None:
        return img

    bx0, by0, bx1, by1 = rect
    crop = img.crop(rect)
    crop_mask = binary.crop(rect)

    if scale < 0.999:
        small_size = (
            max(64, int(crop.width * scale)),
            max(64, int(crop.height * scale)),
        )
        small = crop.resize(small_size, RESAMPLE)
        small_mask = crop_mask.resize(small_size, Image.NEAREST)
        result = _lama_call(lama, small, small_mask)
        if not isinstance(result, Image.Image):
            result = Image.fromarray(result)
        result = result.convert("RGB")
        if result.size != small_size:
            result = result.crop((0, 0, small_size[0], small_size[1]))
        result = result.resize(crop.size, RESAMPLE)
    else:
        result = _lama_call(lama, crop, crop_mask)
        if not isinstance(result, Image.Image):
            result = Image.fromarray(result)
        result = result.convert("RGB")
        # LaMa pad ảnh lên bội số của 8 rồi trả về ảnh đã pad -> cắt lại đúng vùng.
        if result.size != crop.size:
            result = result.crop((0, 0, crop.size[0], crop.size[1]))

    if feather > 0:
        soft = crop_mask.filter(ImageFilter.GaussianBlur(feather))
        result = Image.composite(result, crop, soft)

    out = img.copy()
    out.paste(result, (bx0, by0))
    return out


# --- Đường nhanh cho video: cắt vùng 1 lần, chạy AI theo lô -----------------

def _lama_video_prepare(
    mask: Image.Image, feather: int, context: float = 0.35, min_side: int = 256
) -> dict:
    """Chuẩn bị vùng cắt + mask cho toàn bộ video (chỉ tính 1 lần).

    Trả về ``rect`` (khung cắt trên khung hình), ``mask`` (bool H×W, đã pad),
    ``soft`` (float32 H×W×1 để trộn mép mờ) và ``size`` (H, W thật của vùng cắt).
    """
    import numpy as np

    binary = mask.convert("L").point(_MASK_LUT)
    rect = _lama_crop_rect(binary, context=context, min_side=min_side)
    if rect is None:
        raise RuntimeError("Chưa có vùng logo nào để xóa.")

    bx0, by0, bx1, by1 = rect
    crop_mask = binary.crop(rect)
    h, w = by1 - by0, bx1 - bx0
    ph, pw = (-h) % 8, (-w) % 8

    mask_arr = np.asarray(crop_mask, dtype=np.uint8)
    mask_pad = np.pad(mask_arr, ((0, ph), (0, pw)), mode="constant") > 60

    soft_img = crop_mask.filter(ImageFilter.GaussianBlur(feather)) if feather > 0 else crop_mask
    soft = np.asarray(soft_img, dtype=np.float32) / 255.0
    soft = soft[:, :, None]
    soft_pad = np.pad(soft, ((0, ph), (0, pw), (0, 0)), mode="constant")

    return {"rect": rect, "mask": mask_pad, "soft": soft_pad, "size": (h, w)}


def _lama_video_batch(lama, crops_rgb, prep: dict):
    """Chạy LaMa cho nhiều khung cùng lúc. ``crops_rgb``: (N, H, W, 3) uint8."""
    import numpy as np
    import torch

    h, w = prep["size"]
    ph, pw = prep["mask"].shape[0] - h, prep["mask"].shape[1] - w
    if ph or pw:
        crops_rgb = np.pad(
            crops_rgb, ((0, 0), (0, ph), (0, pw), (0, 0)), mode="symmetric"
        )

    n = crops_rgb.shape[0]
    img = torch.from_numpy(np.ascontiguousarray(crops_rgb)).to(lama.device)
    img = img.permute(0, 3, 1, 2).float().div_(255.0)
    m = torch.from_numpy(prep["mask"].astype(np.float32)).to(lama.device)
    mh, mw = m.shape
    m = m.unsqueeze(0).unsqueeze(0).expand(n, 1, mh, mw)

    with torch.jit.optimized_execution(False), torch.inference_mode():
        out = lama.model(img, m)
        out = out.clamp(0.0, 1.0).mul(255.0).permute(0, 2, 3, 1).to(torch.uint8)
    out = out.cpu().numpy()
    return out[:, :h, :w]


# ---------------------------------------------------------------------------
# Lật / xoay ảnh
# ---------------------------------------------------------------------------

# Khóa kỹ thuật -> nhãn tiếng Việt (dùng chung cho giao diện và dòng lệnh).
FLIP_MODES = {
    "horizontal": "Lật ngang (trái ↔ phải)",
    "vertical": "Lật dọc (trên ↔ dưới)",
    "both": "Lật 180° (vừa ngang vừa dọc)",
    "rotate90ccw": "Xoay 90° sang trái",
    "rotate90cw": "Xoay 90° sang phải",
}

# Gõ tắt ở dòng lệnh (có dấu hoặc không dấu đều nhận).
_FLIP_ALIASES = {
    "horizontal": "horizontal", "ngang": "horizontal", "lat-ngang": "horizontal",
    "h": "horizontal", "mirror": "horizontal",
    "vertical": "vertical", "doc": "vertical", "dọc": "vertical",
    "lat-doc": "vertical", "v": "vertical",
    "both": "both", "180": "both", "lat-180": "both", "ca-hai": "both", "cả-hai": "both",
    "rotate90ccw": "rotate90ccw", "ccw": "rotate90ccw", "trai": "rotate90ccw",
    "trái": "rotate90ccw", "xoay-trai": "rotate90ccw", "xoay-90-trai": "rotate90ccw",
    "rotate90cw": "rotate90cw", "cw": "rotate90cw", "phai": "rotate90cw",
    "phải": "rotate90cw", "xoay-phai": "rotate90cw", "xoay-90-phai": "rotate90cw",
}


def normalize_flip_mode(mode: str) -> str:
    """Chuẩn hóa kiểu lật/xoay (nhận cả tiếng Việt có dấu lẫn không dấu)."""
    key = (mode or "").strip().lower()
    if key in _FLIP_ALIASES:
        return _FLIP_ALIASES[key]
    raise ValueError(
        f"Kiểu lật không hợp lệ: {mode!r}. Chọn một trong: {', '.join(FLIP_MODES)}"
    )


def transform_image(image: Image.Image, mode: str) -> Image.Image:
    """Lật / xoay ảnh. Lật thì giữ nguyên kích thước, xoay 90° thì đổi chiều rộng-cao."""
    key = normalize_flip_mode(mode)
    if key == "horizontal":
        return image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if key == "vertical":
        return image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    if key == "both":
        return image.transpose(Image.Transpose.ROTATE_180)
    if key == "rotate90ccw":
        return image.transpose(Image.Transpose.ROTATE_90)
    return image.transpose(Image.Transpose.ROTATE_270)  # rotate90cw


def process_flip(
    image: Image.Image,
    mode: str,
    boxes=None,
    radius: int = 0,
    feather: int = 3,
    method: str = "fast",
) -> Image.Image:
    """Lật / xoay ảnh — nếu có `boxes` thì XÓA LOGO TRƯỚC rồi mới lật.

    Xóa trước (theo vùng đã chọn trên ảnh gốc) rồi mới lật, nên một lượt chạy cho ra
    file vừa sạch logo vừa đã lật / xoay.
    """
    if boxes:
        image = remove_logos_on_image(
            image, boxes, radius=radius, feather=feather, method=method
        )
    return transform_image(image, mode)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

# ==========================================================================
# PHẦN 2 — CỬA SỔ XÓA LOGO
# ==========================================================================
# -*- coding: utf-8 -*-

# Thư mục chứa tool + các file logo đi kèm (tự bỏ qua khi quét ảnh).
# Khi đóng gói thành .exe (PyInstaller onefile), ``__file__`` trỏ vào thư mục
# tạm bị xóa sau khi thoát -> phải dùng thư mục chứa file .exe.
def _app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = _app_dir()
BUILTIN_LOGOS = ("logo_gemini.png", "logo_gemini_chu.png", "logo_gemini_trang.png")

# Trạng thái hiển thị trong bảng danh sách ảnh.
STATUS_TEXT = {
    "idle": "Sẵn sàng",
    "working": "Đang xử lý…",
    "done": "✓ Xong",
    "skip": "Bỏ qua (đã có)",
    "error": "✗ Lỗi",
    "cancelled": "Đã hủy",
}


METHOD_LABELS = {
    "Tự động (AI nếu đã cài)": "auto",
    "AI LaMa — sạch nhất, không mờ vết": "lama",
    "Nhanh — inpainting cổ điển (có thể mờ)": "fast",
}

# Nhãn giao diện -> khóa kỹ thuật của chức năng lật/xoay.
FLIP_LABELS = {label: key for key, label in FLIP_MODES.items()}

# Ô "Kiểu lật" gồm: không lật + 5 kiểu lật / xoay.
FLIP_NONE_LABEL = "Không lật (giữ nguyên ảnh)"
FLIP_CHOICES = {FLIP_NONE_LABEL: "none", **FLIP_LABELS}

# Kiểu sắp xếp danh sách ảnh (nhãn giao diện -> khóa kỹ thuật).
SORT_LABELS = {
    "Thời gian — mới nhất trước": "time_desc",
    "Thời gian — cũ nhất trước": "time_asc",
    "Tên file (A → Z)": "name",
}

# Tỉ lệ khung xem trước (nhãn giao diện -> tỉ lệ rộng:cao).
ZOOM_LABELS = {
    "16:9 — ngang rộng": (16, 9),
    "4:3 — ngang": (4, 3),
    "1:1 — vuông": (1, 1),
    "3:4 — dọc": (3, 4),
    "9:16 — dọc cao (điện thoại)": (9, 16),
}

BOX_COLORS = ("#ef4444", "#f59e0b", "#22c55e", "#06b6d4", "#e879f9")


def parse_box(text: str) -> tuple[float, float, float, float]:
    """Nhận 'x0,y0,x1,y1' (phần trăm hoặc tỉ lệ 0..1)."""
    parts = [p.strip() for p in text.replace(";", ",").split(",") if p.strip()]
    if len(parts) != 4:
        raise ValueError(f"Không hiểu vùng: {text!r} (cần dạng x0,y0,x1,y1)")
    values = [float(p) for p in parts]
    if max(values) > 1.0:
        values = [v / 100.0 for v in values]
    if min(values) < 0.0:
        raise ValueError("Tọa độ không được âm")
    if max(values) > 1.0:
        raise ValueError("Tọa độ không được vượt quá 100%")
    return tuple(values)  # type: ignore[return-value]


def boxes_to_percent(items) -> list[tuple[float, float, float, float]]:
    return [
        (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        for x0, y0, x1, y1 in items
    ]


def dest_path_for(src: str, in_dir: str, out_dir: str, suffix: str, always_suffix: bool = False) -> str:
    """Đường dẫn file kết quả. Giữ cấu trúc thư mục con khi xử lý đệ quy.

    ``always_suffix=True`` buộc thêm hậu tố kể cả khi thư mục đích khác thư mục ảnh
    (dùng cho chế độ “xóa logo + lật” lưu chung thư mục với kết quả xóa logo để
    không ghi đè file xóa logo thường).
    """
    src = os.path.abspath(src)
    in_dir = os.path.abspath(in_dir)
    out_dir = os.path.abspath(out_dir)
    if always_suffix or os.path.normcase(in_dir) == os.path.normcase(out_dir):
        stem, ext = os.path.splitext(os.path.basename(src))
        return os.path.join(out_dir, f"{stem}{suffix}{ext}")
    return os.path.join(out_dir, os.path.relpath(src, in_dir))


# ---------------------------------------------------------------------------
# Video — xóa logo trên từng khung hình (giữ nguyên âm thanh)
# ---------------------------------------------------------------------------

VIDEO_EXTENSIONS = {
    ".mp4",
    ".m4v",
    ".mov",
    ".mkv",
    ".avi",
    ".webm",
    ".wmv",
    ".flv",
    ".ts",
    ".mpg",
    ".mpeg",
}


def is_video_file(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in VIDEO_EXTENSIONS


def scan_videos(folder: str, recursive: bool = False) -> list[str]:
    """Danh sách video trong thư mục (đã sắp xếp theo tên)."""
    found: list[str] = []
    if recursive:
        for root, _dirs, files in os.walk(folder):
            found.extend(os.path.join(root, f) for f in files if is_video_file(f))
    else:
        with os.scandir(folder) as it:
            found = [e.path for e in it if e.is_file() and is_video_file(e.name)]
    return sorted(found, key=lambda p: os.path.basename(p).lower())


def ffmpeg_path() -> str | None:
    """Đường dẫn ffmpeg nếu máy có (dùng để ghép lại âm thanh gốc)."""
    import shutil

    return shutil.which("ffmpeg")


def _rotate_frame(frame, rotation: int, cv2_mod):
    if rotation == 90:
        return cv2_mod.rotate(frame, cv2_mod.ROTATE_90_CLOCKWISE)
    if rotation == 180:
        return cv2_mod.rotate(frame, cv2_mod.ROTATE_180)
    if rotation == 270:
        return cv2_mod.rotate(frame, cv2_mod.ROTATE_90_COUNTERCLOCKWISE)
    return frame


def video_info(path: str) -> dict:
    """Thông tin cơ bản của video (kích thước sau khi xoay, fps, số khung)."""
    cv2_mod = get_cv2()
    if cv2_mod is None:
        raise RuntimeError("Cần OpenCV (pip install opencv-python) để xử lý video.")
    cap = cv2_mod.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError(f"Không mở được video: {path}")
    try:
        fps = float(cap.get(cv2_mod.CAP_PROP_FPS) or 0) or 25.0
        width = int(cap.get(cv2_mod.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2_mod.CAP_PROP_FRAME_HEIGHT) or 0)
        frames = int(cap.get(cv2_mod.CAP_PROP_FRAME_COUNT) or 0)
        rotation = int(cap.get(cv2_mod.CAP_PROP_ORIENTATION_META) or 0)
    finally:
        cap.release()
    rotation = rotation % 360
    if rotation not in (90, 180, 270):
        rotation = 0
    if rotation in (90, 270):
        width, height = height, width
    duration = frames / fps if frames and fps else 0.0
    return {
        "fps": fps,
        "width": width,
        "height": height,
        "frames": frames,
        "duration": duration,
        "rotation": rotation,
    }


def read_video_frame(path: str, seconds: float = 0.0) -> Image.Image:
    """Đọc 1 khung hình (đã xoay đúng chiều) để xem trước."""
    cv2_mod = get_cv2()
    if cv2_mod is None:
        raise RuntimeError("Cần OpenCV (pip install opencv-python) để xử lý video.")
    cap = cv2_mod.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError(f"Không mở được video: {path}")
    try:
        if seconds > 0:
            cap.set(cv2_mod.CAP_PROP_POS_MSEC, seconds * 1000.0)
        ok, frame = cap.read()
        if not ok:
            cap.set(cv2_mod.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
        if not ok:
            raise RuntimeError("Không đọc được khung hình nào từ video.")
        rotation = int(cap.get(cv2_mod.CAP_PROP_ORIENTATION_META) or 0) % 360
    finally:
        cap.release()
    if rotation in (90, 180, 270):
        frame = _rotate_frame(frame, rotation, cv2_mod)
    return Image.fromarray(frame[:, :, ::-1].copy())


def remove_logo_video(
    src: str,
    dest: str,
    boxes: Sequence[tuple[float, float, float, float]],
    method: str = "auto",
    radius: int | None = None,
    feather: int = 4,
    crf: int = 17,
    preset: str = "veryfast",
    keep_audio: bool = True,
    ai_scale: float = 1.0,
    batch_size: int = 6,
    progress=None,
    cancel=None,
    status=None,
) -> dict:
    """Xóa logo trên toàn bộ video.

    Đọc khung hình bằng OpenCV, xóa logo bằng đúng lõi của phần ảnh (LaMa AI
    hoặc inpainting cổ điển), rồi ghi lại H.264 + giữ nguyên âm thanh gốc bằng
    ffmpeg. ``progress(done, total, fps)`` được gọi sau mỗi khung; ``cancel`` là
    ``threading.Event`` để dừng giữa chừng.
    """
    import subprocess

    import numpy as np

    cv2_mod = get_cv2()
    if cv2_mod is None:
        raise RuntimeError("Cần OpenCV (pip install opencv-python) để xử lý video.")
    if not os.path.isfile(src):
        raise RuntimeError(f"Không tìm thấy video: {src}")

    info = video_info(src)
    width, height, fps = info["width"], info["height"], info["fps"]
    total = info["frames"] or 0
    rotation = info["rotation"]
    if width <= 0 or height <= 0:
        raise RuntimeError("Video không hợp lệ (kích thước bằng 0).")

    mask = boxes_to_mask((width, height), boxes, radius=0)
    if mask.getbbox() is None:
        raise RuntimeError("Chưa có vùng logo nào để xóa.")
    # Nới rộng vùng xóa để lấy luôn viền mờ / quầng sáng quanh logo.
    grown = _grow_mask(mask, max(4, int(min(width, height) * 0.005)))

    lama = get_lama() if method in ("auto", "lama") else None
    if lama is None and method == "lama":
        raise RuntimeError(
            "Chưa cài model AI LaMa. Chạy: pip install -r requirements-ai.txt"
        )
    use_lama = lama is not None

    prep = None
    if use_lama:
        try:
            prep = _lama_video_prepare(grown, feather=feather)
        except Exception:  # noqa: BLE001
            use_lama = False

    def erase(image: Image.Image) -> Image.Image:
        if use_lama:
            return erase_with_lama(image, grown, feather=feather, scale=ai_scale)
        return inpaint_region(image, mask, radius=radius, feather=feather)

    os.makedirs(os.path.dirname(os.path.abspath(dest)) or ".", exist_ok=True)
    stem, ext = os.path.splitext(dest)
    part = f"{stem}.part{ext or '.mp4'}"
    if os.path.exists(part):
        os.remove(part)

    encoder = ffmpeg_path()
    pipe = None
    writer = None
    if encoder:
        cmd = [
            encoder, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-pix_fmt", "bgr24",
            "-s", f"{width}x{height}", "-r", f"{fps:.6f}", "-i", "-",
        ]
        if keep_audio:
            cmd += ["-i", src, "-map", "0:v:0", "-map", "1:a?",
                    "-c:a", "aac", "-b:a", "192k"]
        cmd += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf),
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", part]
        pipe = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    else:
        writer = cv2_mod.VideoWriter(
            part, cv2_mod.VideoWriter_fourcc(*"mp4v"), fps, (width, height)
        )
        if not writer.isOpened():
            raise RuntimeError("Không tạo được file video đầu ra.")

    cap = cv2_mod.VideoCapture(src)
    if not cap.isOpened():
        raise RuntimeError(f"Không mở được video: {src}")

    done = 0
    started = time.perf_counter()
    stopped = False
    error: str | None = None
    batch_ok = bool(use_lama and prep is not None)

    def write_frame(out_bgr) -> bool:
        nonlocal done
        if pipe is not None:
            try:
                pipe.stdin.write(out_bgr.tobytes())
            except (BrokenPipeError, OSError):
                return False
        else:
            writer.write(out_bgr)
        done += 1
        if progress is not None:
            elapsed = max(1e-6, time.perf_counter() - started)
            progress(done, total, done / elapsed)
        return True

    def erase_single(frames) -> None:
        for f in frames:
            img = Image.fromarray(f[:, :, ::-1].copy())
            img = erase(img)
            f[:] = np.asarray(img)[:, :, ::-1]

    def erase_batch(frames) -> None:
        bx0, by0, bx1, by1 = prep["rect"]
        crops = np.stack([f[by0:by1, bx0:bx1] for f in frames])
        rgb = np.ascontiguousarray(crops[:, :, :, ::-1])
        out = _lama_video_batch(lama, rgb, prep)
        h, w = prep["size"]
        soft = prep["soft"][:h, :w]
        base = rgb[:, :h, :w].astype(np.float32)
        blend = out.astype(np.float32) * soft + base * (1.0 - soft)
        bgr = np.ascontiguousarray(blend.astype(np.uint8)[:, :, :, ::-1])
        for index, f in enumerate(frames):
            f[by0:by1, bx0:bx1] = bgr[index]

    def process(frames) -> bool:
        nonlocal batch_ok
        if use_lama and batch_ok:
            try:
                erase_batch(frames)
            except Exception:  # noqa: BLE001
                batch_ok = False  # hết bộ nhớ GPU -> quay về từng khung
                if os.environ.get("WM_DEBUG"):
                    import traceback

                    traceback.print_exc()
                erase_single(frames)
        else:
            erase_single(frames)
        for f in frames:
            if not write_frame(f):
                return False
        return True

    # Chạy sẵn 1 lần đúng kích thước vùng cắt để nạp kernel CUDA.
    if use_lama and batch_ok:
        try:
            ch, cw = prep["size"]
            dummy = np.full((2, ch, cw, 3), 127, dtype=np.uint8)
            _lama_video_batch(lama, dummy, prep)
        except Exception:  # noqa: BLE001
            batch_ok = False
        if status is not None:
            status("Bắt đầu xóa logo…")

    pending: list = []
    try:
        while True:
            if cancel is not None and cancel.is_set():
                stopped = True
                break
            ok, frame = cap.read()
            if not ok:
                break
            if rotation:
                frame = _rotate_frame(frame, rotation, cv2_mod)
            pending.append(frame)
            if len(pending) >= max(1, int(batch_size)):
                if not process(pending):
                    break
                pending.clear()
        if pending and not stopped:
            process(pending)
            pending.clear()
    except Exception as exc:  # noqa: BLE001
        error = str(exc)
    finally:
        cap.release()
        if pipe is not None:
            try:
                if pipe.stdin:
                    pipe.stdin.close()
            except Exception:  # noqa: BLE001
                pass
            if stopped:
                pipe.terminate()
            try:
                _, err = pipe.communicate(timeout=120)
            except Exception:  # noqa: BLE001
                pipe.kill()
                _, err = b"", b""
            if pipe.returncode not in (0, None) and error is None:
                error = (err or b"").decode("utf-8", "replace").strip() or "ffmpeg lỗi"
        if writer is not None:
            writer.release()

    if stopped:
        if os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass
        return {"cancelled": True, "frames": done, "out": dest}
    if error:
        if os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass
        raise RuntimeError(error)
    if done == 0:
        raise RuntimeError("Không đọc được khung hình nào từ video.")

    os.replace(part, dest)
    return {
        "cancelled": False,
        "frames": done,
        "out": dest,
        "seconds": time.perf_counter() - started,
        "audio": bool(encoder and keep_audio),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _remove_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Xóa logo/watermark khỏi ảnh bằng inpainting.")
    parser.add_argument("--input", "-i", default=None, help="File ảnh hoặc thư mục ảnh.")
    parser.add_argument(
        "--box",
        action="append",
        default=None,
        help="Vùng xóa 'x0,y0,x1,y1' (phần trăm). Dùng nhiều lần cho nhiều vùng.",
    )
    parser.add_argument("--output", "-o", default=None, help="Thư mục kết quả (mặc định: <input>_da_xoa, hoặc <input>_da_xoa_lat khi có --flip).")
    parser.add_argument(
        "--suffix",
        default=None,
        help="Hậu tố file khi lưu cùng thư mục (mặc định _daxoa, hoặc _daxoa_lat khi có --flip).",
    )
    parser.add_argument(
        "--flip",
        default=None,
        help="Xóa logo xong LẬT/XOAY luôn trong cùng 1 file. Kiểu: "
        + ", ".join(FLIP_MODES)
        + " (hoặc: ngang, doc, 180, trai, phai).",
    )
    parser.add_argument("--radius", type=int, default=0, help="Bán kính inpainting (0 = tự động).")
    parser.add_argument("--feather", type=int, default=3, help="Độ mờ mép vùng xóa (mặc định 3).")
    parser.add_argument(
        "--method",
        choices=("auto", "lama", "fast"),
        default="auto",
        help="auto = LaMa AI nếu đã cài, lama = bắt buộc AI, fast = inpainting cổ điển.",
    )
    parser.add_argument("--recursive", action="store_true", help="Xử lý cả thư mục con.")
    parser.add_argument("--overwrite", action="store_true", help="Ghi đè file kết quả đã có.")
    parser.add_argument("--quality", type=int, default=92, help="Chất lượng JPG/WEBP (mặc định 92).")
    return parser


def run_remove_cli(args: argparse.Namespace) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

    if not args.input or not args.box:
        print("Cần cả --input và --box. Ví dụ:\n"
              '  python watermark_tool.py remove -i "anh.jpg" --box "77,87,98,99"', file=sys.stderr)
        return 1

    boxes = boxes_to_percent([parse_box(b) for b in args.box])

    flip_mode = None
    if args.flip:
        try:
            flip_mode = normalize_flip_mode(args.flip)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1

    if args.method == "lama" and not core.lama_available():
        print(
            "Chưa cài model AI LaMa.\nChạy: pip install -r requirements-ai.txt",
            file=sys.stderr,
        )
        return 1
    if args.method == "auto":
        args.method = "lama" if core.lama_available() else "fast"
    print(f"Phương pháp: {'LaMa AI (generative erase)' if args.method == 'lama' else 'inpainting nhanh'}")
    if flip_mode:
        print(f"Đồng thời lật/xoay: {FLIP_MODES[flip_mode]}")

    src = os.path.abspath(args.input)

    if os.path.isfile(src):
        files = [src]
        in_dir = os.path.dirname(src)
    else:
        in_dir = src
        files = core.scan_images(src, recursive=args.recursive)

    if not files:
        print("Không tìm thấy ảnh nào.")
        return 1

    suffix = args.suffix or ("_daxoa_lat" if flip_mode else "_daxoa")
    if args.output:
        out_dir = os.path.abspath(args.output)
    else:
        out_dir = in_dir + ("_da_xoa_lat" if flip_mode else "_da_xoa")
    os.makedirs(out_dir, exist_ok=True)

    quality = args.quality
    done = skipped = error = 0

    for index, path in enumerate(files, 1):
        dest = dest_path_for(path, in_dir, out_dir, suffix)
        if os.path.exists(dest) and not args.overwrite and os.path.normcase(dest) != os.path.normcase(path):
            skipped += 1
            print(f"[bỏ qua] {os.path.basename(dest)}")
            continue
        try:
            image = core.load_image(path)
            if flip_mode:
                result = core.process_flip(
                    image,
                    flip_mode,
                    boxes=boxes,
                    radius=args.radius,
                    feather=args.feather,
                    method=args.method,
                )
            else:
                result = core.remove_logos_on_image(
                    image, boxes, radius=args.radius, feather=args.feather, method=args.method
                )
            core.save_image(result, dest, quality)
            done += 1
            print(f"[xong]   {os.path.basename(path)}  ->  {os.path.basename(dest)}")
        except Exception as exc:  # noqa: BLE001
            error += 1
            print(f"[LỖI]   {os.path.basename(path)}: {exc}", file=sys.stderr)
        print(f"  -> {index}/{len(files)}")

    print(f"\nHoàn tất: {done} xong, {skipped} bỏ qua, {error} lỗi. Kết quả: {out_dir}")
    return 0 if error == 0 else 2


def _flip_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Lật / xoay ảnh hàng loạt (không đè ảnh gốc)."
    )
    parser.add_argument("--input", "-i", default=None, help="File ảnh hoặc thư mục ảnh.")
    parser.add_argument(
        "--mode",
        "-m",
        default="horizontal",
        help="Kiểu lật: " + ", ".join(FLIP_MODES) + " (hoặc: ngang, doc, 180, trai, phai).",
    )
    parser.add_argument("--output", "-o", default=None, help="Thư mục kết quả (mặc định: <input>_da_lat).")
    parser.add_argument("--suffix", default="_lat", help="Hậu tố file khi lưu cùng thư mục (mặc định _lat).")
    parser.add_argument("--recursive", action="store_true", help="Xử lý cả thư mục con.")
    parser.add_argument("--overwrite", action="store_true", help="Ghi đè file kết quả đã có.")
    parser.add_argument("--quality", type=int, default=92, help="Chất lượng JPG/WEBP (mặc định 92).")
    return parser


def run_flip_cli(args: argparse.Namespace) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

    if not args.input:
        print("Cần --input. Ví dụ:\n"
              '  python watermark_tool.py flip -i "anh.jpg" --mode ngang', file=sys.stderr)
        return 1

    try:
        mode = normalize_flip_mode(args.mode)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Kiểu: {FLIP_MODES[mode]}")

    src = os.path.abspath(args.input)
    if os.path.isfile(src):
        files = [src]
        in_dir = os.path.dirname(src)
    else:
        in_dir = src
        files = core.scan_images(src, recursive=args.recursive)

    if not files:
        print("Không tìm thấy ảnh nào.")
        return 1

    out_dir = os.path.abspath(args.output) if args.output else in_dir + "_da_lat"
    os.makedirs(out_dir, exist_ok=True)

    done = skipped = error = 0
    for index, path in enumerate(files, 1):
        dest = dest_path_for(path, in_dir, out_dir, args.suffix)
        if os.path.exists(dest) and not args.overwrite and os.path.normcase(dest) != os.path.normcase(path):
            skipped += 1
            print(f"[bỏ qua] {os.path.basename(dest)}")
            continue
        try:
            image = core.load_image(path)
            core.save_image(core.transform_image(image, mode), dest, args.quality)
            done += 1
            print(f"[xong]   {os.path.basename(path)}  ->  {os.path.basename(dest)}")
        except Exception as exc:  # noqa: BLE001
            error += 1
            print(f"[LỖI]   {os.path.basename(path)}: {exc}", file=sys.stderr)
        print(f"  -> {index}/{len(files)}")

    print(f"\nHoàn tất: {done} xong, {skipped} bỏ qua, {error} lỗi. Kết quả: {out_dir}")
    return 0 if error == 0 else 2


# ---------------------------------------------------------------------------
# CLI — video
# ---------------------------------------------------------------------------

def _video_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Xóa logo/watermark khỏi video (giữ nguyên âm thanh)."
    )
    parser.add_argument("--input", "-i", required=True, help="File video hoặc thư mục video.")
    parser.add_argument(
        "--box",
        action="append",
        default=None,
        help="Vùng xóa 'x0,y0,x1,y1' (phần trăm). Dùng nhiều lần cho nhiều vùng.",
    )
    parser.add_argument(
        "--output", "-o", default=None,
        help="File .mp4 hoặc thư mục kết quả (mặc định: cạnh video gốc, hậu tố _daxoa).",
    )
    parser.add_argument(
        "--method", choices=("auto", "lama", "fast"), default="auto",
        help="auto = LaMa AI nếu đã cài, lama = bắt buộc AI, fast = inpainting cổ điển.",
    )
    parser.add_argument("--radius", type=int, default=0, help="Bán kính inpainting (0 = tự động).")
    parser.add_argument("--feather", type=int, default=4, help="Độ mờ mép vùng xóa (mặc định 4).")
    parser.add_argument("--crf", type=int, default=17, help="Chất lượng H.264 (nhỏ = nét hơn, mặc định 17).")
    parser.add_argument(
        "--preset", default="veryfast",
        choices=("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"),
        help="Tốc độ nén của ffmpeg (mặc định veryfast).",
    )
    parser.add_argument("--no-audio", action="store_true", help="Bỏ âm thanh (mặc định giữ nguyên).")
    parser.add_argument("--overwrite", action="store_true", help="Ghi đè file kết quả đã có.")
    return parser


def run_video_cli(args: argparse.Namespace) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

    boxes = boxes_to_percent([parse_box(item) for item in (args.box or [])])
    if not boxes:
        print("Thiếu --box \"x0,y0,x1,y1\" (phần trăm).", file=sys.stderr)
        return 2

    src = os.path.abspath(args.input)
    out_dir = None
    if os.path.isdir(src):
        files = scan_videos(src, recursive=False)
        if not files:
            print(f"Không tìm thấy video nào trong: {src}", file=sys.stderr)
            return 2
        out_dir = os.path.abspath(args.output) if args.output else src + "_daxoa_video"
        os.makedirs(out_dir, exist_ok=True)
        jobs = [(path, os.path.join(out_dir, os.path.splitext(os.path.basename(path))[0] + "_daxoa.mp4")) for path in files]
    else:
        if not os.path.isfile(src):
            print(f"Không tìm thấy video: {src}", file=sys.stderr)
            return 2
        if args.output and os.path.isdir(args.output):
            dest = os.path.join(args.output, os.path.splitext(os.path.basename(src))[0] + "_daxoa.mp4")
        elif args.output:
            dest = os.path.abspath(args.output)
        else:
            dest = os.path.splitext(src)[0] + "_daxoa.mp4"
        jobs = [(src, dest)]

    print(f"Phương pháp: {'LaMa AI (generative erase)' if args.method != 'fast' else 'inpainting nhanh'}")
    print(f"Giữ âm thanh: {'không' if args.no_audio else 'có'}")
    if not ffmpeg_path():
        print("(!) Không tìm thấy ffmpeg — video ra sẽ KHÔNG có âm thanh.", file=sys.stderr)

    done = skipped = error = 0
    for index, (path, dest) in enumerate(jobs, 1):
        if os.path.exists(dest) and not args.overwrite:
            skipped += 1
            print(f"[bỏ qua] {os.path.basename(dest)} (đã có)")
            continue
        print(f"\n[{index}/{len(jobs)}] {os.path.basename(path)}")
        try:
            info = video_info(path)
            total = info["frames"] or 0

            def progress(n, total_frames, speed, _total=total):
                total_frames = total_frames or _total
                if total_frames:
                    pct = 100.0 * n / total_frames
                    print(
                        f"\r  {n}/{total_frames} khung ({pct:5.1f}%) · {speed:5.1f} khung/s",
                        end="", flush=True,
                    )
                else:
                    print(f"\r  {n} khung · {speed:5.1f} khung/s", end="", flush=True)

            result = remove_logo_video(
                path,
                dest,
                boxes,
                method=args.method,
                radius=args.radius,
                feather=args.feather,
                crf=args.crf,
                preset=args.preset,
                keep_audio=not args.no_audio,
                progress=progress,
                status=lambda text: print("  " + text, flush=True),
            )
            print()
            if result.get("cancelled"):
                print("  đã hủy")
                continue
            done += 1
            print(
                f"[xong]   {os.path.basename(path)}  ->  {os.path.basename(dest)}"
                f"  ({result['frames']} khung, {result['seconds']:.1f}s)"
            )
        except Exception as exc:  # noqa: BLE001
            error += 1
            print(f"\n[LỖI]   {os.path.basename(path)}: {exc}", file=sys.stderr)

    target = out_dir if os.path.isdir(src) else os.path.dirname(jobs[0][1])
    print(f"\nHoàn tất: {done} xong, {skipped} bỏ qua, {error} lỗi. Kết quả: {target}")
    return 0 if error == 0 else 2


# ---------------------------------------------------------------------------
# Giao diện
# ---------------------------------------------------------------------------

class RemoverWindow(ttk.Frame):
    """Bảng chính: xóa logo / watermark và lật – xoay ảnh hàng loạt."""

    def __init__(self, master=None, initial_folder: str | None = None) -> None:
        super().__init__(master)
        self._ai_started = False

        self._items: dict[str, dict] = {}
        self._iid_by_path: dict[str, str] = {}
        self._boxes: list[tuple[float, float, float, float]] = []
        self._drag_start: tuple[int, int] | None = None
        self._drag_box: tuple[int, int, int, int] | None = None
        self._current_box_selection: tuple[float, float, float, float] | None = None
        self._showing_result = False
        self._view: tuple[float, int, int] | None = None  # scale, offx, offy
        self._original: Image.Image | None = None  # ảnh gốc đã nạp (chưa lật)
        self._base: Image.Image | None = None  # ảnh đang làm việc (đã lật theo kiểu chọn)
        self._result: Image.Image | None = None
        self._current_path: str | None = None
        self._flip_by_path: dict[str, str] = {}  # kiểu lật riêng của từng ảnh
        self._photo: ImageTk.PhotoImage | None = None
        self._queue: queue.Queue = queue.Queue()
        self._worker: threading.Thread | None = None
        self._cancel = threading.Event()
        self._preview_after: str | None = None
        self._auto_fit = True  # đang tự canh kích thước cho vừa một màn hình

        self._build_ui()
        self._ai_ready: bool | None = None
        self._ai_msg = ""
        if initial_folder and os.path.isdir(initial_folder):
            self._use_folder(initial_folder)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        style = ttk.Style(self)
        for theme in ("vista", "clam", "default"):
            if theme in style.theme_names():
                style.theme_use(theme)
                break
        style.configure(".", font=("Segoe UI", 10))
        style.configure("Treeview", rowheight=28, font=("Segoe UI", 10))
        style.configure("Status.TLabel", foreground="#475569")

        header = tk.Frame(self, bg="#7f1d1d")
        header.pack(fill="x")
        tk.Label(
            header, text="Xóa logo & lật / xoay ảnh", bg="#7f1d1d", fg="white",
            font=("Segoe UI Semibold", 16),
        ).pack(anchor="w", padx=14, pady=(7, 1))
        tk.Label(
            header,
            text="Chọn kiểu lật cho ảnh → kéo khung quanh logo → bấm “Xóa logo…”.",
            bg="#7f1d1d", fg="#fecaca", font=("Segoe UI", 9),
        ).pack(anchor="w", padx=14, pady=(0, 7))
        tk.Button(
            header, text="Xóa logo video…", command=self._open_video_window,
            bg="#fca5a5", fg="#7f1d1d", activebackground="#fecaca", relief="flat", bd=0,
            padx=14, pady=5, cursor="hand2", font=("Segoe UI Semibold", 10),
        ).pack(side="right", padx=14, pady=8)

        outer = ttk.Frame(self)
        outer.pack(fill="both", expand=True)
        outer.rowconfigure(0, weight=1)
        outer.columnconfigure(0, weight=1)

        self._scroll_canvas = tk.Canvas(outer, bg="#f1f5f9", highlightthickness=0, bd=0)
        self._scroll_canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(
            outer, orient="vertical", command=self._scroll_canvas.yview
        )
        scrollbar.grid(row=0, column=1, sticky="ns")
        self._scroll_canvas.configure(yscrollcommand=scrollbar.set)

        body = ttk.Frame(self._scroll_canvas, padding=(10, 7))
        self._body = body
        self._body_window = self._scroll_canvas.create_window(
            (0, 0), window=body, anchor="nw"
        )
        body.bind("<Configure>", self._on_body_configure)
        self._scroll_canvas.bind("<Configure>", self._on_canvas_configure)

        paths = ttk.LabelFrame(body, text="Thư mục", padding=(8, 5))
        paths.pack(fill="x")
        paths.columnconfigure(1, weight=1)
        paths.columnconfigure(5, weight=1)

        ttk.Label(paths, text="Thư mục ảnh:").grid(row=0, column=0, sticky="w")
        self.source_var = tk.StringVar()
        ttk.Entry(paths, textvariable=self.source_var).grid(
            row=0, column=1, sticky="ew", padx=(6, 8)
        )
        ttk.Button(paths, text="Chọn…", width=7, command=self._choose_source).grid(row=0, column=2)
        ttk.Button(paths, text="Quét lại", width=8, command=self._rescan).grid(row=0, column=3, padx=(6, 12))

        ttk.Label(paths, text="Lưu kết quả:").grid(row=0, column=4, sticky="w")
        self.output_var = tk.StringVar()
        self.output_var.trace_add("write", lambda *_a: self._update_flip_dest())
        ttk.Entry(paths, textvariable=self.output_var).grid(
            row=0, column=5, sticky="ew", padx=(6, 8)
        )
        ttk.Button(paths, text="Chọn…", width=7, command=self._choose_output).grid(row=0, column=6)
        ttk.Button(paths, text="Mở thư mục", width=10, command=self._open_output).grid(
            row=0, column=7, padx=(6, 0)
        )

        main = ttk.Frame(body)
        self._main = main
        main.pack(fill="x", expand=False, pady=(7, 0))
        # hai bên chia đều: khung chọn vùng logo rộng ngang danh sách ảnh
        main.columnconfigure(0, weight=1, uniform="cot")
        main.columnconfigure(1, weight=1, uniform="cot")
        main.rowconfigure(0, weight=0)

        # -------- danh sách ảnh
        left = ttk.LabelFrame(main, text="Danh sách ảnh", padding=(8, 5))
        self._left = left
        left.grid(row=0, column=0, sticky="new", padx=(0, 5))
        # danh sách ảnh giữ chiều cao gọn (vài dòng) — KHÔNG giãn chiếm chỗ thừa,
        # để nhường chỗ cho ảnh xem trước và cho mọi chức năng hiện đủ trên màn hình
        left.rowconfigure(1, weight=0)
        left.columnconfigure(0, weight=1)

        bar = ttk.Frame(left)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        ttk.Button(bar, text="Chọn tất cả", command=lambda: self._set_all(True)).pack(side="left")
        ttk.Button(bar, text="Bỏ chọn", command=lambda: self._set_all(False)).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Đảo chọn", command=self._invert).pack(side="left", padx=(6, 0))
        self.count_var = tk.StringVar(value="0 / 0 ảnh")
        ttk.Label(bar, textvariable=self.count_var, style="Status.TLabel").pack(side="right", padx=(8, 0))
        self.sort_var = tk.StringVar(value=list(SORT_LABELS)[0])
        sort_box = ttk.Combobox(
            bar, textvariable=self.sort_var, values=list(SORT_LABELS),
            state="readonly", width=14,
        )
        sort_box.pack(side="right", padx=(4, 0))
        sort_box.bind("<<ComboboxSelected>>", lambda _e: self._rescan())
        sort_box.bind("<MouseWheel>", self._on_mousewheel)
        ttk.Label(bar, text="Xếp theo:").pack(side="right")

        wrap = ttk.Frame(left)
        wrap.grid(row=1, column=0, sticky="ew")
        wrap.rowconfigure(0, weight=0)
        wrap.columnconfigure(0, weight=1)

        columns = ("check", "name", "size", "status")
        self.tree = ttk.Treeview(
            wrap, columns=columns, show="headings", selectmode="extended", height=4
        )
        for col, text, width, anchor in (
            ("check", "", 34, "center"),
            ("name", "Tên ảnh", 300, "w"),
            ("size", "Kích thước", 88, "center"),
            ("status", "Trạng thái", 108, "w"),
        ):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor=anchor, stretch=(col == "name"))
        self.tree.tag_configure("done", foreground="#15803d")
        self.tree.tag_configure("error", foreground="#b91c1c")
        self.tree.tag_configure("working", foreground="#1d4ed8")
        yscroll = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<Button-1>", self._on_tree_click)
        self.tree.bind("<space>", self._on_space)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._load_selected())
        ttk.Label(
            left,
            text="Tool không tick sẵn ảnh nào — tick ☑ ở cột đầu những ảnh cần xử lý, "
                 "hoặc bấm “Xóa logo trên ảnh đang mở” nếu chỉ làm 1 ảnh.",
            style="Status.TLabel",
            wraplength=540,
        ).grid(row=3, column=0, sticky="w", pady=(4, 0))

        # -------- canvas + vùng xóa
        right = ttk.LabelFrame(main, text="Chọn vùng logo (kéo chuột trên ảnh)", padding=(8, 5))
        right.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        # KHÔNG cho hàng chứa khung ảnh giãn: khung ôm đúng ảnh, không để lộ nền thừa
        right.rowconfigure(0, weight=0)
        right.columnconfigure(0, weight=1)

        # khung chứa ảnh: canh giữa, chỉ rộng đúng bằng ảnh
        self.preview_holder = ttk.Frame(right)
        self.preview_holder.grid(row=0, column=0)

        self.canvas = tk.Canvas(
            self.preview_holder, bg="#111827", highlightthickness=0, bd=0, width=430, height=260
        )
        self.canvas.pack()
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Configure>", lambda _e: self._schedule_render())

        box_area = ttk.Frame(left)
        box_area.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        box_area.columnconfigure(0, weight=1)
        ttk.Label(box_area, text="Danh sách vùng cần xóa:").grid(row=0, column=0, sticky="w")
        ttk.Label(box_area, text="Tỉ lệ khung:").grid(row=0, column=1, sticky="e", padx=(8, 0))
        self.zoom_var = tk.StringVar(value="9:16 — dọc cao (điện thoại)")
        zoom_box = ttk.Combobox(
            box_area, textvariable=self.zoom_var, values=list(ZOOM_LABELS),
            state="readonly", width=22,
        )
        zoom_box.grid(row=0, column=2, sticky="e", padx=(6, 0))
        zoom_box.bind("<<ComboboxSelected>>", lambda _e: self._schedule_render())
        zoom_box.bind("<MouseWheel>", self._on_mousewheel)
        self.box_list = tk.Listbox(box_area, height=2, font=("Segoe UI", 10))
        self.box_list.grid(row=1, column=0, sticky="ew", pady=(2, 0))
        btns = ttk.Frame(box_area)
        btns.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        ttk.Button(btns, text="Thêm vùng đang kéo", command=self._add_box).pack(side="left")
        ttk.Button(btns, text="Xóa vùng đã chọn", command=self._remove_box).pack(side="left", padx=(6, 0))
        ttk.Button(btns, text="Xóa hết", command=self._clear_boxes).pack(side="left", padx=(6, 0))

        tune = ttk.Frame(left)
        tune.grid(row=4, column=0, sticky="ew", pady=(6, 0))
        row_a = ttk.Frame(tune)
        row_a.pack(anchor="w")
        ttk.Label(row_a, text="Độ mờ mép:").pack(side="left")
        self.feather_var = tk.IntVar(value=3)
        ttk.Spinbox(row_a, from_=0, to=12, width=4, textvariable=self.feather_var).pack(
            side="left", padx=(4, 12)
        )
        ttk.Label(row_a, text="Bán kính sửa:").pack(side="left")
        self.radius_var = tk.IntVar(value=0)
        ttk.Spinbox(row_a, from_=0, to=80, width=4, textvariable=self.radius_var).pack(
            side="left", padx=(4, 0)
        )
        ttk.Label(row_a, text="Phương pháp xóa:").pack(side="left", padx=(10, 0))
        self.method_var = tk.StringVar(value=list(METHOD_LABELS)[0])
        method_box = ttk.Combobox(
            row_a,
            textvariable=self.method_var,
            values=list(METHOD_LABELS),
            state="readonly",
            width=24,
        )
        method_box.pack(side="left", padx=(6, 0))
        method_box.bind("<MouseWheel>", self._on_mousewheel)

        self.ai_var = tk.StringVar(value="")
        ttk.Label(tune, textvariable=self.ai_var, style="Status.TLabel").pack(
            anchor="w", pady=(3, 0)
        )

        self.info_var = tk.StringVar(value="Chọn một ảnh trong danh sách để bắt đầu")
        ttk.Label(left, textvariable=self.info_var, style="Status.TLabel").grid(
            row=5, column=0, sticky="w", pady=(4, 0)
        )

        # -------- lật / xoay ảnh
        flip = ttk.LabelFrame(
            body, text="Lật / xoay ảnh (mỗi ảnh giữ kiểu lật riêng — chọn kiểu là ảnh lật ngay)", padding=(8, 5)
        )
        flip.pack(fill="x", pady=(7, 0))

        row_f1 = ttk.Frame(flip)
        row_f1.pack(anchor="w")
        ttk.Label(row_f1, text="Kiểu của ảnh này:").pack(side="left")
        self.flip_var = tk.StringVar(value=FLIP_NONE_LABEL)
        flip_box = ttk.Combobox(
            row_f1, textvariable=self.flip_var, values=list(FLIP_CHOICES),
            state="readonly", width=26,
        )
        flip_box.pack(side="left", padx=(6, 12))
        flip_box.bind("<<ComboboxSelected>>", lambda _e: self._on_flip_mode_change())
        flip_box.bind("<MouseWheel>", self._on_mousewheel)
        self.flip_dest_var = tk.StringVar()
        ttk.Label(row_f1, textvariable=self.flip_dest_var, style="Status.TLabel").pack(
            side="left", padx=(0, 8)
        )
        ttk.Button(row_f1, text="Mở thư mục", width=11, command=self._open_flip_output).pack(
            side="left"
        )

        self.flip_hint_var = tk.StringVar(
            value="Chưa ảnh nào có kiểu lật — chọn kiểu ở đây để lật ảnh đang mở."
        )
        ttk.Label(flip, textvariable=self.flip_hint_var, style="Status.TLabel").pack(
            anchor="w", pady=(4, 0)
        )

        # -------- hành động
        actions = ttk.Frame(body)
        self._actions = actions
        actions.pack(fill="x", pady=(8, 0))
        actions.columnconfigure(3, weight=1)

        self.apply_btn = tk.Button(
            actions, text="Xóa logo trên ảnh đang mở", command=self._apply_current,
            bg="#2563eb", fg="white", activebackground="#1d4ed8", relief="flat", bd=0,
            padx=14, pady=5, cursor="hand2", font=("Segoe UI Semibold", 10),
        )
        self.apply_btn.grid(row=0, column=0, sticky="w")
        self.batch_btn = tk.Button(
            actions, text="Xóa logo trên TẤT CẢ ảnh đã chọn", command=self._apply_batch,
            bg="#b91c1c", fg="white", activebackground="#991b1b", relief="flat", bd=0,
            padx=14, pady=5, cursor="hand2", font=("Segoe UI Semibold", 10),
        )
        self.batch_btn.grid(row=0, column=1, padx=(8, 0))
        ttk.Button(actions, text="Xem ảnh gốc", command=self._toggle_view).grid(row=0, column=2, padx=(8, 12))
        self.progress = ttk.Progressbar(actions, mode="determinate", maximum=100)
        self.progress.grid(row=0, column=3, sticky="ew")
        self.status_var = tk.StringVar(value="Sẵn sàng")
        ttk.Label(actions, textvariable=self.status_var, style="Status.TLabel").grid(
            row=1, column=0, columnspan=4, sticky="w", pady=(5, 0)
        )

        self._update_flip_dest()

    # ------------------------------------------------------- Cuộn trang
    def _on_body_configure(self, _event=None) -> None:
        self._scroll_canvas.configure(scrollregion=self._scroll_canvas.bbox("all"))

    def _on_canvas_configure(self, event=None) -> None:
        self._sync_scroll()
        # cửa sổ vừa đổi chiều cao -> vẽ lại để ảnh xem trước co/giãn cho vừa
        page_h = self._scroll_canvas.winfo_height()
        if page_h != getattr(self, "_last_page_h", -1):
            self._last_page_h = page_h
            self._schedule_render()

    def _sync_scroll(self) -> None:
        """Cập nhật chiều cao vùng cuộn + ép khối giữa co lại nếu thiếu chỗ.

        Mục tiêu: mọi chức năng nằm trong một màn hình, không phải kéo xuống.
        Khối giữa (danh sách ảnh + khung xem ảnh) sẽ tự nhỏ lại theo chiều cao cửa sổ.
        """
        page_h = self._scroll_canvas.winfo_height()
        self._scroll_canvas.itemconfigure(
            self._body_window,
            width=self._scroll_canvas.winfo_width(),
            height=max(page_h, self._body.winfo_reqheight()),
        )
        self._scroll_canvas.configure(scrollregion=self._scroll_canvas.bbox("all"))

    def _on_mousewheel(self, event) -> str | None:
        widget = self.winfo_containing(event.x_root, event.y_root)
        while widget is not None:
            if widget is self.tree:  # con trỏ ở danh sách ảnh -> để danh sách tự cuộn
                return None
            widget = getattr(widget, "master", None)
        step = -1 if event.delta > 0 else 1
        self._scroll_canvas.yview_scroll(step * 3, "units")
        return "break"

    def on_show(self, folder: str | None = None, force: bool = False) -> None:
        """Gọi khi tab “Xóa logo” được mở: nạp AI (1 lần) và lấy thư mục ảnh."""
        if not self._ai_started:
            self._ai_started = True
            # Trì hoãn: để cửa sổ hiện ra và vẽ xong trước khi nạp AI (nạp torch
            # rất nặng, nếu làm ngay sẽ khiến app trông như bị treo lúc mở).
            self.ai_var.set("AI LaMa: sẽ nạp sau khi cửa sổ mở…")
            self.after(1200, self._start_ai_preload)
        folder = (folder or "").strip()
        if not folder or not os.path.isdir(folder):
            return
        folder = os.path.abspath(folder)
        current = self.source_var.get().strip()
        if not current:
            self._use_folder(folder)
        elif force and os.path.abspath(current) != folder:
            # được gọi từ bên ngoài: đồng bộ theo thư mục mới
            self._use_folder(folder)

    # -------------------------------------------------------------- Quét ảnh
    def _use_folder(self, folder: str) -> None:
        """Đặt thư mục ảnh + thư mục kết quả mặc định cho cả xóa logo và lật ảnh."""
        folder = os.path.abspath(folder)
        self.source_var.set(folder)
        self.output_var.set(os.path.join(folder, "da_xoa"))
        self._update_flip_dest()
        self._rescan()

    def _flip_dest_dir(self) -> str:
        """Thư mục nhận kết quả (ô “Lưu kết quả” ở khung Thư mục)."""
        return self._remove_out_dir()

    def _update_flip_dest(self) -> None:
        """Hiện đường dẫn kết quả (tự lưu, không cần chọn thư mục)."""
        if not hasattr(self, "flip_dest_var"):
            return
        if self._flip_on():
            self.flip_dest_var.set(f"Kết quả (đã lật) tự lưu vào: {self._flip_dest_dir()}")
        else:
            self.flip_dest_var.set(f"Kết quả tự lưu vào: {self._flip_dest_dir()}")

    def _on_flip_mode_change(self) -> None:
        """Đổi kiểu lật → ảnh đang mở lật ngay. Kiểu này ghi riêng cho ảnh đó, ảnh khác không đổi."""
        if self._current_path is not None:
            if self._flip_on():
                self._flip_by_path[self._current_path] = self.flip_var.get()
            else:
                self._flip_by_path.pop(self._current_path, None)
        if self._original is not None:
            self._base = self._flip_image(self._original)
            self._result = None
            self._showing_result = False
            self._schedule_render()
        self._update_flip_dest()
        self._update_flip_hint()
        if self._original is not None and self._flip_on():
            self.info_var.set(
                f"Đã lật theo kiểu “{self.flip_var.get()}” cho ảnh này — ảnh khác giữ nguyên kiểu lật của riêng nó."
            )

    def _update_flip_hint(self) -> None:
        """Cho biết bao nhiêu ảnh trong danh sách đang có kiểu lật."""
        if not hasattr(self, "flip_hint_var"):
            return
        n = len(self._flip_by_path)
        if not n:
            self.flip_hint_var.set("Chưa ảnh nào có kiểu lật — chọn kiểu ở đây để lật ảnh đang mở.")
        else:
            self.flip_hint_var.set(
                f"{n} ảnh trong danh sách đang có kiểu lật (chỉ những ảnh đó là bị lật)."
            )

    def _open_flip_output(self) -> None:
        out = os.path.abspath(self._flip_dest_dir())
        if not os.path.isdir(out):
            messagebox.showinfo(
                "Chưa có thư mục", f"Chưa có kết quả lật / xoay.\nThư mục sẽ là:\n{out}"
            )
            return
        try:
            os.startfile(out)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Không mở được", str(exc))

    def _choose_source(self) -> None:
        folder = filedialog.askdirectory(title="Chọn thư mục ảnh")
        if folder:
            self._use_folder(folder)

    def _choose_output(self) -> None:
        initial = self.output_var.get().strip() or self.source_var.get().strip() or "."
        folder = filedialog.askdirectory(title="Chọn thư mục lưu kết quả", initialdir=initial)
        if folder:
            self.output_var.set(os.path.normpath(folder))

    def _open_output(self) -> None:
        out = self.output_var.get().strip() or self.source_var.get().strip() or "."
        out = os.path.abspath(out)
        if not os.path.isdir(out):
            messagebox.showinfo("Chưa có thư mục", f"Thư mục chưa tồn tại:\n{out}")
            return
        try:
            os.startfile(out)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Không mở được", str(exc))

    def _open_video_window(self) -> None:
        """Mở cửa sổ xóa logo video (dùng lại 1 cửa sổ nếu đã mở)."""
        win = getattr(self, "_video_win", None)
        if win is not None and win.winfo_exists():
            win.deiconify()
            win.lift()
            win.focus_force()
            return
        self._video_win = VideoRemoverWindow(
            self.winfo_toplevel(),
            initial_folder=self.source_var.get().strip() or APP_DIR,
        )

    def _sort_key(self) -> str:
        """Kiểu sắp xếp danh sách ảnh (mặc định: thời gian mới nhất trước)."""
        return SORT_LABELS.get(self.sort_var.get(), "name")

    def _rescan(self) -> None:
        folder = self.source_var.get().strip()
        if not folder or not os.path.isdir(folder):
            if folder:
                messagebox.showwarning("Không tìm thấy thư mục", folder)
            return
        out = self.output_var.get().strip()
        exclude = [os.path.join(APP_DIR, name) for name in BUILTIN_LOGOS]
        if out:
            exclude.append(out)
        self._update_flip_dest()
        try:
            files = core.scan_images(
                folder,
                recursive=False,
                exclude_dirs=[out] if out else [],
                exclude_files=exclude,
                sort=self._sort_key(),
            )
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Lỗi quét thư mục", str(exc))
            return

        self.tree.delete(*self.tree.get_children())
        self._items.clear()
        self._iid_by_path.clear()
        self._current_path = None
        self._flip_by_path.clear()
        self._base = self._result = self._original = None

        for index, path in enumerate(files):
            iid = str(index)
            try:
                with Image.open(path) as im:
                    size_text = f"{im.width} × {im.height}"
            except Exception:  # noqa: BLE001
                size_text = "?"
            self.tree.insert("", "end", iid=iid, values=("☐", os.path.basename(path), size_text, STATUS_TEXT["idle"]))
            self._items[iid] = {"path": path, "checked": False}
            self._iid_by_path[path] = iid

        self._update_counts()
        self.flip_var.set(FLIP_NONE_LABEL)
        self._update_flip_hint()
        if files:
            self.tree.selection_set("0")
            self.status_var.set(f"Đã tìm thấy {len(files)} ảnh.")
        else:
            self.status_var.set("Không tìm thấy ảnh nào.")

    def _set_all(self, checked: bool) -> None:
        for iid, item in self._items.items():
            item["checked"] = checked
            self.tree.set(iid, "check", "☑" if checked else "☐")
        self._update_counts()

    def _invert(self) -> None:
        for iid, item in self._items.items():
            item["checked"] = not item["checked"]
            self.tree.set(iid, "check", "☑" if item["checked"] else "☐")
        self._update_counts()

    def _toggle(self, iid: str) -> None:
        item = self._items.get(iid)
        if item:
            item["checked"] = not item["checked"]
            self.tree.set(iid, "check", "☑" if item["checked"] else "☐")
            self._update_counts()

    def _update_counts(self) -> None:
        total = len(self._items)
        checked = sum(1 for i in self._items.values() if i["checked"])
        self.count_var.set(f"{checked} / {total} ảnh được tick ☑")
        if checked:
            self.batch_btn.configure(text=f"Xóa logo trên {checked} ảnh được tick ☑")
        else:
            self.batch_btn.configure(text="Xóa logo trên ảnh được tick ☑")

    def _on_tree_click(self, event) -> str | None:
        if self.tree.identify("region", event.x, event.y) == "cell" and self.tree.identify_column(event.x) == "#1":
            iid = self.tree.identify_row(event.y)
            if iid:
                self.tree.selection_set(iid)
                self.tree.focus(iid)
                self._toggle(iid)
                return "break"
        return None

    def _on_space(self, _event) -> str:
        for iid in self.tree.selection():
            self._toggle(iid)
        return "break"

    # -------------------------------------------------------------- Ảnh & canvas
    def _load_selected(self) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        item = self._items.get(selection[0])
        if not item or item["path"] == self._current_path:
            return
        path = item["path"]
        try:
            self._original = core.load_image(path)
        except Exception as exc:  # noqa: BLE001
            self.info_var.set(f"Không mở được ảnh: {exc}")
            self._original = self._base = None
            self._current_path = path
            self._schedule_render()
            return
        # mỗi ảnh giữ kiểu lật riêng của nó (không phải kiểu lật đang dùng cho ảnh khác)
        self.flip_var.set(self._flip_by_path.get(path, FLIP_NONE_LABEL))
        self._base = self._flip_image(self._original)
        self._current_path = path
        self._result = None
        self._showing_result = False
        self._view = None
        self._update_flip_dest()
        ten_lat = "" if not self._flip_on() else f"  ·  đã lật: {self.flip_var.get()}"
        self.info_var.set(
            f"{os.path.basename(path)}  ·  {self._base.width} × {self._base.height} px{ten_lat}"
        )
        self._schedule_render()

    def _preview_avail_w(self) -> int:
        """Chiều rộng còn trống cho ảnh xem trước (bề ngang của khung chứa ảnh).

        Dùng khung ngoài (``right``) chứ không dùng chính canvas: canvas giờ ôm đúng
        ảnh nên nếu đo theo canvas thì ảnh sẽ teo dần sau mỗi lần vẽ.
        """
        holder = getattr(self, "preview_holder", None)
        if holder is None:
            return max(240, self.canvas.winfo_width())
        # bề ngang khả dụng = bề ngang khung chứa (holder) hoặc của khung ngoài trừ lề
        right = holder.master
        avail = right.winfo_width() - 16  # trừ padding của LabelFrame
        return max(240, int(avail))

    def _do_chi_phi_co_dinh(self) -> None:
        """Đo phần chiều cao KHÔNG dành cho khung ảnh (chạy 1 lần, khi đã có ảnh).

        Tạm đặt khung ảnh 560 px (phải cao hơn cột trái để cột phải quyết định chiều
        cao) rồi đo tổng nội dung; phần vượt quá 560 px chính là tiêu đề + thư mục +
        danh sách ảnh + danh sách vùng + hàng chỉnh + lật/xoay + hàng nút.
        """
        self.update_idletasks()
        canvas_h = self.canvas.winfo_reqheight()
        # Đo với khung ảnh 560 px — phải CAO HƠN cột trái, nếu không cột trái sẽ
        # quyết định chiều cao và phép đo bị lệch (ảnh bị tính nhỏ đi).
        self.canvas.configure(height=560)
        self.update_idletasks()
        # +8 px dự phòng để không bao giờ tràn (tràn 1 px là hiện thanh cuộn)
        self._chi_phi_co_dinh = max(240, int(self._body.winfo_reqheight() - 560) + 8)
        self.canvas.configure(height=canvas_h)
        self.update_idletasks()

    def _preview_budget_h(self) -> int:
        """Chiều cao tối đa cho khung xem trước.

        = chiều cao vùng cuộn − phần chi phí cố định (tiêu đề, thư mục, danh sách ảnh,
        danh sách vùng, hàng nút, mục lật/xoay…). Nhờ vậy mọi chức năng nằm gọn trên
        một màn hình, mà ảnh xem trước vẫn được to nhất có thể.
        """
        page_h = self._scroll_canvas.winfo_height()
        if page_h <= 1:  # chưa vẽ xong
            return 420
        co_dinh = getattr(self, "_chi_phi_co_dinh", 460)
        return max(200, page_h - co_dinh)

    def _schedule_render(self) -> None:
        if self._preview_after is not None:
            self.after_cancel(self._preview_after)
        self._preview_after = self.after(80, self._render)

    def _render(self) -> None:
        self._preview_after = None
        self.canvas.delete("all")

        if self._base is None:
            # chưa chọn ảnh: khung chờ vừa phải, có viền đứt cho biết chỗ kéo ảnh
            self.canvas.configure(width=430, height=150)
            self.canvas.create_text(
                215, 75, text="Chọn một ảnh để xem trước", fill="#64748b"
            )
            return

        image = self._base
        if self._showing_result and self._result is not None:
            image = self._result

        # Khung xem trước có tỉ lệ theo lựa chọn: ảnh được thu cho vừa khít khung đó.
        # Khung chỉ là giới hạn kích thước — KHÔNG vẽ nền/vùng đen, chỉ hiện đúng ảnh.
        ratio = ZOOM_LABELS.get(self.zoom_var.get(), (3, 4))
        rw, rh = ratio
        if not getattr(self, "_da_do_chi_phi", False):
            # lần đầu có ảnh: đo chi phí cố định để biết khung ảnh được cao bao nhiêu
            self._da_do_chi_phi = True
            self._do_chi_phi_co_dinh()
        max_h = self._preview_budget_h()

        # kích thước tối đa theo tỉ lệ đã chọn: ưu tiên rộng hết cỡ, nếu quá cao thì co
        # theo chiều cao cho phép (để không phải kéo xuống)
        avail_w = max(40, self._preview_avail_w())
        avail_h = max(40, max_h)
        frame_w = avail_w
        frame_h = int(frame_w * rh / rw)
        if frame_h > avail_h:
            frame_h = avail_h
            frame_w = int(frame_h * rw / rh)

        # ảnh vừa khít trong khung, giữ đúng tỉ lệ thật, không phóng to quá 100%
        scale = min(frame_w / image.width, frame_h / image.height, 1.0)
        dw = max(1, int(image.width * scale))
        dh = max(1, int(image.height * scale))

        # canvas ôm đúng ảnh (không còn nền đen thừa quanh ảnh)
        if (abs(self.canvas.winfo_reqheight() - (dh + 2)) > 1
                or abs(self.canvas.winfo_reqwidth() - dw) > 1):
            self.canvas.configure(width=dw, height=dh + 2)
            self.update_idletasks()
            self._sync_scroll()
        ch = max(1, self.canvas.winfo_height())
        cw = max(1, self.canvas.winfo_width())

        img_x = max(0, (cw - dw) // 2)
        img_y = max(0, (ch - dh) // 2)
        self._view = (scale, img_x, img_y)
        self._frame = (img_x, img_y, dw, dh)

        shown = image.resize((dw, dh), core.RESAMPLE)
        self._photo = ImageTk.PhotoImage(shown)
        self.canvas.create_image(img_x, img_y, image=self._photo, anchor="nw")
        offx, offy, dw, dh = img_x, img_y, dw, dh

        for i, box in enumerate(self._boxes):
            x0 = offx + box[0] * dw
            y0 = offy + box[1] * dh
            x1 = offx + box[2] * dw
            y1 = offy + box[3] * dh
            color = BOX_COLORS[i % len(BOX_COLORS)]
            self.canvas.create_rectangle(x0, y0, x1, y1, outline=color, width=2)
            self.canvas.create_text(x0 + 4, y0 + 8, text=f"{i + 1}", fill=color, anchor="w")

        if self._drag_box:
            x0, y0, x1, y1 = self._drag_box
            self.canvas.create_rectangle(x0, y0, x1, y1, outline="#facc15", width=2, dash=(5, 3))

    # -------------------------------------------------------------- Vùng kéo
    def _on_press(self, event) -> None:
        if self._base is None or self._view is None:
            return
        self._drag_start = (event.x, event.y)
        self._drag_box = (event.x, event.y, event.x, event.y)

    def _on_drag(self, event) -> None:
        if self._drag_start is None:
            return
        x0, y0 = self._drag_start
        self._drag_box = (x0, y0, event.x, event.y)
        self._schedule_render()

    def _on_release(self, event) -> None:
        if self._drag_start is None or self._view is None:
            return
        x0, y0 = self._drag_start
        self._drag_start = None
        scale, offx, offy = self._view
        box = self._canvas_box_to_image((x0, y0, event.x, event.y))
        self._drag_box = None
        self._schedule_render()
        if box:
            w = abs(event.x - x0)
            h = abs(event.y - y0)
            if w >= 8 and h >= 8:
                self._current_box_selection = box
                self.info_var.set(
                    f"Vùng đã kéo: {box[0] * 100:.1f}%, {box[1] * 100:.1f}% → "
                    f"{box[2] * 100:.1f}%, {box[3] * 100:.1f}%  ·  bấm “Thêm vùng đang kéo”"
                )

    def _canvas_box_to_image(self, box) -> tuple[float, float, float, float] | None:
        if self._base is None or self._view is None:
            return None
        scale, offx, offy = self._view
        x0, y0, x1, y1 = box
        nx0 = (min(x0, x1) - offx) / (self._base.width * scale)
        ny0 = (min(y0, y1) - offy) / (self._base.height * scale)
        nx1 = (max(x0, x1) - offx) / (self._base.width * scale)
        ny1 = (max(y0, y1) - offy) / (self._base.height * scale)
        clamp = lambda v: max(0.0, min(1.0, v))  # noqa: E731
        return clamp(nx0), clamp(ny0), clamp(nx1), clamp(ny1)

    def _add_box(self) -> None:
        selection = self._current_box_selection
        if selection is None:
            messagebox.showinfo("Chưa kéo vùng", "Hãy kéo chuột trên ảnh để chọn vùng logo trước.")
            return
        self._boxes.append(selection)
        self.box_list.insert("end", self._format_box(selection))
        self.box_list.selection_clear(0, "end")
        self.box_list.selection_set("end")
        self.info_var.set(f"Đã thêm vùng. Tổng cộng {len(self._boxes)} vùng.")
        self._schedule_render()

    def _format_box(self, box) -> str:
        return f"{box[0] * 100:.1f}%, {box[1] * 100:.1f}%  →  {box[2] * 100:.1f}%, {box[3] * 100:.1f}%"

    def _remove_box(self) -> None:
        selection = self.box_list.curselection()
        if not selection:
            return
        index = selection[0]
        self.box_list.delete(index)
        del self._boxes[index]
        self._schedule_render()

    def _clear_boxes(self) -> None:
        self.box_list.delete(0, "end")
        self._boxes.clear()
        self._schedule_render()

    # -------------------------------------------------------------- Xóa logo
    def _start_ai_preload(self) -> None:
        """Nạp sẵn model AI trong nền để lần xóa đầu tiên không phải chờ.

        Mọi việc nặng (kiểm tra thư viện + nạp model) đều chạy trong luồng nền;
        luồng chính chỉ cập nhật nhãn trạng thái nên cửa sổ không bị đơ.
        """
        self.ai_var.set("AI LaMa: đang nạp model…")

        def load() -> None:
            self._ai_ready = core.get_lama() is not None
            if not self._ai_ready:
                self._ai_msg = (
                    "AI LaMa: không khả dụng — sẽ dùng chế độ Nhanh (có thể mờ)"
                )

        threading.Thread(target=load, daemon=True).start()
        self.after(400, self._poll_ai)

    def _poll_ai(self) -> None:
        if self._ai_ready is None:
            self.after(400, self._poll_ai)
            return
        self.ai_var.set(
            "AI LaMa: sẵn sàng" if self._ai_ready else self._ai_msg or "AI LaMa: lỗi nạp model"
        )

    def _current_method(self) -> str:
        return METHOD_LABELS.get(self.method_var.get(), "auto")

    def _toggle_view(self) -> None:
        if self._result is None:
            messagebox.showinfo("Chưa có kết quả", "Hãy xóa logo trước để so sánh ảnh gốc / ảnh đã xóa.")
            return
        self._showing_result = not self._showing_result
        self._schedule_render()

    def _apply_current(self) -> None:
        if self._base is None or self._current_path is None:
            messagebox.showinfo("Chưa có ảnh", "Hãy chọn một ảnh trong danh sách.")
            return
        if not self._boxes and not self._flip_on():
            messagebox.showinfo(
                "Chưa có vùng",
                "Hãy kéo vùng logo rồi bấm “Thêm vùng đang kéo”.\n"
                "Nếu chỉ muốn lật ảnh thì chọn kiểu ở mục “Lật / xoay ảnh”.",
            )
            return
        result = self._base
        if self._boxes:
            try:
                result = core.remove_logos_on_image(
                    self._base,
                    self._boxes,
                    radius=self.radius_var.get(),
                    feather=self.feather_var.get(),
                    method=self._current_method(),
                )
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror("Lỗi xử lý", str(exc))
                return
            self._result = result
            self._showing_result = True
            self.info_var.set("Đã xóa logo — bấm “Xem ảnh gốc” để so sánh, hoặc kéo vùng mới để tiếp tục.")
        else:
            self._result = None
            self._showing_result = False
            self.info_var.set("Không có vùng logo → chỉ lật ảnh.")
        self._schedule_render()
        self._save_current(result)

    def _output_plan(self, in_dir: str) -> tuple[str, str, bool]:
        """→ (thư mục lưu, hậu tố file, có bắt buộc thêm hậu tố không).

        - Có vùng logo + có kiểu lật → xóa rồi lật, lưu vào ô “Lưu kết quả”, đuôi `_daxoa_lat`.
        - Có vùng logo, không lật → lưu vào ô “Lưu kết quả” (như trước).
        - Không có vùng logo, có kiểu lật → chỉ lật ảnh, lưu vào `<thư mục ảnh>\\da_lat`.
        """
        flip = self._flip_on()
        if flip and not self._boxes:
            return os.path.join(in_dir, "da_lat"), "_lat", False
        return self._remove_out_dir(in_dir), ("_daxoa_lat" if flip else "_daxoa"), flip

    def _save_current(self, result: Image.Image) -> None:
        in_dir = os.path.dirname(self._current_path)
        out, suffix, always = self._output_plan(in_dir)
        try:
            os.makedirs(out, exist_ok=True)
            dest = dest_path_for(self._current_path, in_dir, out, suffix, always)
            core.save_image(result, dest, 92)
            self.status_var.set(f"Đã lưu: {dest}")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Không lưu được", str(exc))

    def _set_busy(self, busy: bool, total: int = 0) -> None:
        """Bật/tắt các nút hành động trong lúc chạy hàng loạt."""
        state = "disabled" if busy else "normal"
        for btn in (self.apply_btn, self.batch_btn):
            btn.configure(state=state)
        if busy:
            self.progress.configure(maximum=max(1, total), value=0)

    def _apply_batch(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        jobs = [item["path"] for item in self._items.values() if item["checked"]]
        if not jobs:
            messagebox.showinfo(
                "Chưa chọn ảnh",
                "Bạn chưa tick ☑ ảnh nào.\n\n"
                "Hãy tick ☑ ở cột đầu danh sách cho những ảnh cần xử lý, "
                "hoặc bấm “Chọn tất cả”.\n"
                "Nếu chỉ muốn làm 1 ảnh đang mở thì bấm “Xóa logo trên ảnh đang mở”.",
            )
            return
        flip_map = {path: self._flip_by_path.get(path, FLIP_NONE_LABEL) for path in jobs}
        if not self._boxes and not any(v != FLIP_NONE_LABEL for v in flip_map.values()):
            messagebox.showinfo(
                "Chưa có vùng",
                "Hãy kéo vùng logo rồi bấm “Thêm vùng đang kéo” trước.\n\n"
                "Nếu chỉ muốn lật ảnh thì mở ảnh đó và chọn kiểu ở mục “Lật / xoay ảnh” "
                "(mỗi ảnh giữ kiểu lật riêng).",
            )
            return
        in_dir = self.source_var.get().strip()
        if self._boxes:
            out, suffix, always = self._remove_out_dir(in_dir), "_daxoa", False
        else:  # chỉ lật: ảnh nào có kiểu lật thì lưu vào da_lat
            out, suffix, always = os.path.join(in_dir, "da_lat"), "_lat", False
        method = self._current_method()
        if self._boxes and method == "lama" and not core.lama_installed():
            messagebox.showwarning(
                "Chưa cài AI LaMa",
                "Phương pháp AI LaMa cần cài thêm:\n\npip install -r requirements-ai.txt\n\n"
                "Hoặc chọn “Nhanh — inpainting cổ điển”.",
            )
            return
        try:
            os.makedirs(out, exist_ok=True)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Không tạo được thư mục", str(exc))
            return

        self._cancel.clear()
        self._set_busy(True, len(jobs))
        self.status_var.set(f"Đang xử lý 0/{len(jobs)} ảnh…")

        for path in jobs:
            iid = self._iid_by_path.get(path)
            if iid:
                self.tree.set(iid, "status", STATUS_TEXT["idle"])
                self.tree.item(iid, tags=())

        self._worker = threading.Thread(
            target=self._run_batch,
            args=(
                jobs,
                in_dir,
                out,
                list(self._boxes),
                self.radius_var.get(),
                self.feather_var.get(),
                method,
                flip_map,
                suffix,
                always,
            ),
            daemon=True,
        )
        self._worker.start()
        self.after(80, self._poll)

    def _run_batch(self, jobs, in_dir, out, boxes, radius, feather, method, flip_map, suffix, always_suffix) -> None:
        stats = {"done": 0, "skipped": 0, "error": 0}
        try:
            for index, path in enumerate(jobs, 1):
                if self._cancel.is_set():
                    break
                self._queue.put(("status", path, "working"))
                flip_mode = FLIP_CHOICES.get(flip_map.get(path, FLIP_NONE_LABEL), "none")
                if not boxes and flip_mode == "none":
                    # không có vùng logo và ảnh này cũng không có kiểu lật -> không có gì để làm
                    stats["skipped"] += 1
                    self._queue.put(("status", path, "idle"))
                    self._queue.put(("progress", index))
                    continue
                # mỗi ảnh mang kiểu lật riêng: tên file nói rõ ảnh đó có lật hay không
                img_suffix = ("_daxoa_lat" if flip_mode != "none" else "_daxoa") if boxes else suffix
                img_always = bool(boxes and flip_mode != "none")
                dest = dest_path_for(path, in_dir, out, img_suffix, img_always)
                try:
                    if os.path.normcase(os.path.abspath(dest)) != os.path.normcase(os.path.abspath(path)):
                        image = core.load_image(path)
                        if flip_mode != "none":  # lật trước, rồi xóa logo trên ảnh đã lật
                            image = core.transform_image(image, flip_mode)
                        if boxes:
                            image = core.remove_logos_on_image(
                                image, boxes, radius=radius, feather=feather, method=method
                            )
                        core.save_image(image, dest, 92)
                        stats["done"] += 1
                        self._queue.put(("status", path, "done"))
                    else:
                        stats["skipped"] += 1
                        self._queue.put(("status", path, "idle"))
                except Exception as exc:  # noqa: BLE001
                    stats["error"] += 1
                    self._queue.put(("status", path, "error"))
                    self._queue.put(("error", path, str(exc)))
                self._queue.put(("progress", index))
        except Exception as exc:  # noqa: BLE001
            self._queue.put(("error", "", f"Lỗi không xác định: {exc}"))
        finally:
            self._queue.put(("finished", stats, out))

    # ---------------------------------------------------------- Lật / xoay
    def _flip_mode(self) -> str:
        """Kiểu lật đang chọn ('none' = không lật)."""
        return FLIP_CHOICES.get(self.flip_var.get(), "none")

    def _flip_on(self) -> bool:
        return self._flip_mode() != "none"

    def _flip_image(self, image: Image.Image) -> Image.Image:
        """Lật / xoay ảnh theo kiểu đang chọn (không đụng tới ảnh gốc trên đĩa)."""
        mode = self._flip_mode()
        if mode == "none":
            return image
        return core.transform_image(image, mode)

    def _remove_out_dir(self, base: str = "") -> str:
        """Thư mục “Lưu kết quả” của phần xóa logo (mặc định <base>\da_xoa)."""
        out = self.output_var.get().strip()
        if out:
            return out
        return os.path.join(base or self.source_var.get().strip() or APP_DIR, "da_xoa")

    def _poll(self) -> None:
        finished = None
        while True:
            try:
                msg = self._queue.get_nowait()
            except queue.Empty:
                break
            kind = msg[0]
            if kind == "status":
                _, path, status = msg
                iid = self._iid_by_path.get(path)
                if iid:
                    self.tree.set(iid, "status", STATUS_TEXT[status])
                    self.tree.item(iid, tags=() if status == "idle" else (status,))
            elif kind == "progress":
                _, index = msg
                self.progress.configure(value=index)
                self.status_var.set(f"Đang xử lý {index}/{self.progress['maximum']} ảnh…")
            elif kind == "error":
                _, path, detail = msg
                print(f"[LỖI] {path}: {detail}", file=sys.stderr)
            elif kind == "finished":
                finished = msg

        if finished:
            stats, out = finished[1], finished[2]
            self._set_busy(False)
            tom_tat = (
                f"{stats['done']} xong, {stats['skipped']} bỏ qua, {stats['error']} lỗi → {out}"
            )
            self.status_var.set("Hoàn tất: " + tom_tat)
            if stats["error"]:
                messagebox.showwarning("Hoàn tất có lỗi", tom_tat)
            else:
                messagebox.showinfo("Hoàn tất", tom_tat)
        else:
            self.after(80, self._poll)


def open_remover(master=None, folder: str | None = None) -> RemoverWindow:
    """Trả về bảng “Xóa logo”. Nếu master là cửa sổ chính -> dùng bảng có sẵn."""
    rem = getattr(master, "remover", None) if master is not None else None
    if rem is not None:
        rem.on_show(folder, force=True)
        host = master.winfo_toplevel()
        try:
            host.lift()
        except Exception:  # noqa: BLE001
            pass
        return rem
    # Dùng độc lập (không qua cửa sổ chính): mở cửa sổ riêng
    holder = tk.Toplevel(master)
    holder.title("Xóa logo & lật ảnh")
    width = max(900, min(1220, holder.winfo_screenwidth() - 80))
    height = max(560, min(800, holder.winfo_screenheight() - 110))
    holder.geometry(f"{width}x{height}")
    holder.minsize(880, 520)
    frame = RemoverWindow(holder, initial_folder=folder)
    frame.pack(fill="both", expand=True)
    holder.bind("<MouseWheel>", frame._on_mousewheel)
    frame.on_show(folder)
    return frame

# ==========================================================================
# PHẦN 3 — CỬA SỔ CHÍNH (chỉ xóa logo)
# ==========================================================================
# -*- coding: utf-8 -*-


class VideoRemoverWindow(tk.Toplevel):
    """Cửa sổ xóa logo trên một hoặc nhiều video: thêm video → kéo khung → chạy."""

    def __init__(self, master=None, initial_folder: str | None = None) -> None:
        super().__init__(master)
        self.title("Xóa logo video")
        self.configure(bg="#f1f5f9")
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        # Canh theo vùng làm việc thật (trừ taskbar) để không bị che hàng nút dưới.
        try:
            import ctypes
            from ctypes import wintypes

            rect = wintypes.RECT()
            ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
            work_x, work_y = rect.left, rect.top
            work_w, work_h = rect.right - rect.left, rect.bottom - rect.top
        except Exception:  # noqa: BLE001
            work_x = work_y = 0
            work_w, work_h = screen_w, screen_h
        width = min(1040, work_w - 40)
        height = min(820, work_h - 60)
        pos_x = work_x + max(0, (work_w - width) // 2)
        pos_y = work_y + max(36, (work_h - height) // 2)
        self.geometry(f"{width}x{height}+{pos_x}+{pos_y}")
        self.minsize(860, 600)

        self._items: dict[str, dict] = {}
        self._iid_by_path: dict[str, str] = {}
        self._seq = 0
        self._path: str | None = None
        self._info: dict = {}
        self._frame: Image.Image | None = None
        self._result: Image.Image | None = None
        self._boxes: list[tuple[float, float, float, float]] = []
        self._drag: tuple[float, float, float, float] | None = None
        self._view: tuple[float, int, int, int, int] | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self._queue: queue.Queue = queue.Queue()
        self._worker: threading.Thread | None = None
        self._cancel = threading.Event()
        self._tool_buttons: list[ttk.Button] = []

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if initial_folder and os.path.isdir(initial_folder):
            self._last_dir = initial_folder
        else:
            self._last_dir = APP_DIR

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        header = tk.Frame(self, bg="#0f172a")
        header.pack(fill="x")
        tk.Label(
            header, text="Xóa logo video", bg="#0f172a", fg="white",
            font=("Segoe UI Semibold", 15),
        ).pack(anchor="w", padx=14, pady=(6, 1))
        tk.Label(
            header,
            text="Thêm một hoặc nhiều video → tick ☑ video cần xóa → kéo khung quanh logo → "
                 "“Bắt đầu xóa”. Cùng một vùng logo áp dụng cho mọi video, âm thanh giữ nguyên.",
            bg="#0f172a", fg="#cbd5e1", font=("Segoe UI", 9),
        ).pack(anchor="w", padx=14, pady=(0, 6))

        body = ttk.Frame(self, padding=(10, 8))
        body.pack(fill="both", expand=True)

        # -------- danh sách video
        files = ttk.LabelFrame(body, text="Danh sách video", padding=(8, 5))
        files.pack(fill="x")
        files.columnconfigure(0, weight=1)

        bar = ttk.Frame(files)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 5))

        def tool_button(text: str, command, padx: int = 0) -> ttk.Button:
            button = ttk.Button(bar, text=text, command=command)
            button.pack(side="left", padx=(padx, 0))
            self._tool_buttons.append(button)
            return button

        tool_button("Thêm video…", self._add_videos)
        tool_button("Thêm thư mục…", self._add_folder, 6)
        tool_button("Chọn tất cả", lambda: self._set_all(True), 6)
        tool_button("Bỏ chọn", lambda: self._set_all(False), 6)
        tool_button("Đảo chọn", self._invert, 6)
        tool_button("Bỏ khỏi danh sách", self._remove_selected, 6)
        self.count_var = tk.StringVar(value="0 video")
        ttk.Label(bar, textvariable=self.count_var, style="Status.TLabel").pack(
            side="right", padx=(8, 0)
        )

        wrap = ttk.Frame(files)
        wrap.grid(row=1, column=0, sticky="ew")
        wrap.columnconfigure(0, weight=1)

        columns = ("check", "name", "info", "status")
        self.tree = ttk.Treeview(
            wrap, columns=columns, show="headings", selectmode="extended", height=3
        )
        for col, text, width, anchor, stretch in (
            ("check", "", 34, "center", False),
            ("name", "Tên video", 340, "w", True),
            ("info", "Thông tin", 190, "w", False),
            ("status", "Trạng thái", 100, "w", False),
        ):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor=anchor, stretch=stretch)
        self.tree.tag_configure("done", foreground="#15803d")
        self.tree.tag_configure("error", foreground="#b91c1c")
        self.tree.tag_configure("working", foreground="#1d4ed8")
        yscroll = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.grid(row=0, column=0, sticky="ew")
        yscroll.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<Button-1>", self._on_tree_click)
        self.tree.bind("<space>", self._on_space)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._load_selected())

        self.info_var = tk.StringVar(value="Chưa chọn video")
        ttk.Label(files, textvariable=self.info_var, style="Status.TLabel").grid(
            row=2, column=0, sticky="w", pady=(4, 0)
        )

        # -------- khung xem trước
        self.canvas = tk.Canvas(body, bg="#111827", highlightthickness=0, bd=0, height=260)
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Configure>", lambda _e: self._render())

        seek = ttk.Frame(body)
        seek.columnconfigure(1, weight=1)
        ttk.Label(seek, text="Tua:").grid(row=0, column=0, sticky="w")
        self.seek_var = tk.DoubleVar(value=0)
        self.seek = ttk.Scale(
            seek, from_=0, to=1, variable=self.seek_var, command=self._on_seek_drag
        )
        self.seek.grid(row=0, column=1, sticky="ew", padx=(6, 8))
        self.seek.bind("<ButtonRelease-1>", lambda _e: self._seek_to(self.seek_var.get()))
        self.time_var = tk.StringVar(value="0:00 / 0:00")
        ttk.Label(seek, textvariable=self.time_var, style="Status.TLabel").grid(row=0, column=2)

        opts = ttk.Frame(body)
        opts.columnconfigure(0, weight=1)
        opts.columnconfigure(1, weight=1)

        boxes_frame = ttk.LabelFrame(opts, text="Vùng cần xóa (kéo chuột trên khung hình)", padding=(8, 5))
        boxes_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        boxes_frame.columnconfigure(0, weight=1)
        self.box_list = tk.Listbox(boxes_frame, height=3, font=("Segoe UI", 9))
        self.box_list.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Button(boxes_frame, text="Xóa vùng đang chọn", command=self._remove_box).grid(
            row=1, column=0, sticky="w", pady=(5, 0)
        )
        ttk.Button(boxes_frame, text="Xóa hết", command=self._clear_boxes).grid(
            row=1, column=1, sticky="w", pady=(5, 0)
        )

        tune = ttk.LabelFrame(opts, text="Tùy chọn", padding=(8, 5))
        tune.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        tune.columnconfigure(1, weight=1)

        ttk.Label(tune, text="Phương pháp:").grid(row=0, column=0, sticky="w")
        self.method_var = tk.StringVar(value=list(METHOD_LABELS)[0])
        ttk.Combobox(
            tune, textvariable=self.method_var, values=list(METHOD_LABELS),
            state="readonly", width=26,
        ).grid(row=0, column=1, sticky="w", padx=(6, 0))

        ttk.Label(tune, text="Độ mờ mép:").grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.feather_var = tk.IntVar(value=4)
        ttk.Spinbox(tune, from_=0, to=12, width=4, textvariable=self.feather_var).grid(
            row=1, column=1, sticky="w", padx=(6, 0), pady=(4, 0)
        )

        ttk.Label(tune, text="Chất lượng:").grid(row=2, column=0, sticky="w", pady=(4, 0))
        self.quality_var = tk.StringVar(value="Cao (CRF 16)")
        ttk.Combobox(
            tune, textvariable=self.quality_var,
            values=list(VIDEO_CRF), state="readonly", width=18,
        ).grid(row=2, column=1, sticky="w", padx=(6, 0), pady=(4, 0))

        self.audio_var = tk.BooleanVar(value=bool(ffmpeg_path()))
        ttk.Checkbutton(
            tune, text="Giữ âm thanh gốc", variable=self.audio_var,
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))
        if not ffmpeg_path():
            ttk.Label(
                tune, text="Không tìm thấy ffmpeg — video ra sẽ không có tiếng.",
                style="Status.TLabel", wraplength=300,
            ).grid(row=4, column=0, columnspan=2, sticky="w")

        out_row = ttk.Frame(body)
        out_row.columnconfigure(1, weight=1)
        ttk.Label(out_row, text="Lưu vào thư mục:").grid(row=0, column=0, sticky="w")
        self.out_var = tk.StringVar()
        ttk.Entry(out_row, textvariable=self.out_var).grid(
            row=0, column=1, sticky="ew", padx=(6, 8)
        )
        ttk.Button(out_row, text="Chọn…", width=7, command=self._choose_output).grid(row=0, column=2)
        ttk.Button(out_row, text="Mở thư mục", width=11, command=self._open_output).grid(
            row=0, column=3, padx=(6, 0)
        )
        ttk.Label(
            out_row, text="Mỗi video lưu thành: <tên video>_daxoa.mp4",
            style="Status.TLabel",
        ).grid(row=1, column=0, columnspan=4, sticky="w", pady=(2, 0))

        actions = ttk.Frame(body)
        actions.columnconfigure(3, weight=1)
        self.preview_btn = ttk.Button(
            actions, text="Xem thử khung này", command=self._preview_frame
        )
        self.preview_btn.grid(row=0, column=0)
        self.orig_btn = ttk.Button(
            actions, text="Xem khung gốc", command=self._show_original, state="disabled"
        )
        self.orig_btn.grid(row=0, column=1, padx=(6, 0))
        self.start_btn = tk.Button(
            actions, text="Bắt đầu xóa", command=self._start,
            bg="#b91c1c", fg="white", activebackground="#991b1b", relief="flat", bd=0,
            padx=16, pady=5, cursor="hand2", font=("Segoe UI Semibold", 10),
        )
        self.start_btn.grid(row=0, column=2, padx=(10, 10))
        self.progress = ttk.Progressbar(actions, mode="determinate", maximum=100)
        self.progress.grid(row=0, column=3, sticky="ew")
        self.cancel_btn = ttk.Button(actions, text="Hủy", command=self._cancel_run, state="disabled")
        self.cancel_btn.grid(row=0, column=4, padx=(8, 0))
        self.status_var = tk.StringVar(value="Sẵn sàng — bấm “Thêm video…” để bắt đầu.")
        ttk.Label(actions, textvariable=self.status_var, style="Status.TLabel").grid(
            row=1, column=0, columnspan=5, sticky="w", pady=(5, 0)
        )

        # Xếp các hàng điều khiển từ ĐÁY lên trước, khung xem trước nhận phần
        # không gian còn lại. Nhờ vậy nút “Bắt đầu xóa” và các tùy chọn luôn
        # hiện đủ dù màn hình thấp (1024×768, 1366×768…).
        actions.pack(side="bottom", fill="x", pady=(8, 0))
        out_row.pack(side="bottom", fill="x", pady=(6, 0))
        opts.pack(side="bottom", fill="x", pady=(6, 0))
        seek.pack(side="bottom", fill="x")
        self.canvas.pack(fill="both", expand=True, pady=(8, 4))

    # ---------------------------------------------------------- Danh sách
    def _busy(self) -> bool:
        return bool(self._worker and self._worker.is_alive())

    def _add_videos(self) -> None:
        if self._busy():
            return
        types = [("Video", "*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.wmv *.flv *.ts"), ("Tất cả", "*.*")]
        paths = filedialog.askopenfilenames(
            title="Chọn video (giữ Ctrl/Shift để chọn nhiều)",
            initialdir=self._last_dir, filetypes=types,
        )
        if paths:
            self._last_dir = os.path.dirname(paths[0])
            self._add_paths(list(paths))

    def _add_folder(self) -> None:
        if self._busy():
            return
        folder = filedialog.askdirectory(title="Chọn thư mục chứa video", initialdir=self._last_dir)
        if not folder:
            return
        self._last_dir = folder
        try:
            paths = core.scan_videos(folder)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Lỗi quét thư mục", str(exc))
            return
        if not paths:
            messagebox.showinfo("Không có video", f"Thư mục không có video nào:\n{folder}")
            return
        self._add_paths(paths)

    def _add_paths(self, paths: list[str]) -> None:
        added = 0
        for path in paths:
            path = os.path.abspath(path)
            if path in self._iid_by_path:
                continue
            self.status_var.set(f"Đang đọc thông tin: {os.path.basename(path)}")
            self.update_idletasks()
            try:
                info = core.video_info(path)
                info_text = (
                    f"{info['width']} × {info['height']}  ·  {self._fmt(info['duration'])}"
                    + (f"  ·  {info['rotation']}°" if info.get("rotation") else "")
                )
            except Exception:  # noqa: BLE001
                info = {}
                info_text = "Không đọc được"
            iid = str(self._seq)
            self._seq += 1
            self.tree.insert(
                "", "end", iid=iid,
                values=("☑", os.path.basename(path), info_text, "Chờ"),
            )
            self._items[iid] = {
                "path": path, "checked": True, "info": info, "status": "idle",
            }
            self._iid_by_path[path] = iid
            added += 1

        if added:
            if not self.out_var.get().strip():
                first_path = next(iter(self._items.values()))["path"]
                self.out_var.set(os.path.dirname(first_path))
            if self._path is None:
                first = self.tree.get_children()
                if first:
                    self.tree.selection_set(first[0])
                    self.tree.focus(first[0])
                    self._load_video(self._items[first[0]]["path"])
            self.status_var.set(
                f"Đã thêm {added} video — tick ☑ video cần xóa rồi bấm “Bắt đầu xóa”."
            )
        else:
            self.status_var.set("Video đã có trong danh sách.")
        self._update_counts()

    def _update_counts(self) -> None:
        total = len(self._items)
        checked = sum(1 for item in self._items.values() if item["checked"])
        self.count_var.set(f"{checked} / {total} video được tick ☑")
        if not self._busy():
            self.start_btn.configure(
                text=f"Bắt đầu xóa ({checked} video)" if checked > 1 else "Bắt đầu xóa"
            )

    def _set_all(self, checked: bool) -> None:
        if self._busy():
            return
        for iid, item in self._items.items():
            item["checked"] = checked
            self.tree.set(iid, "check", "☑" if checked else "☐")
        self._update_counts()

    def _invert(self) -> None:
        if self._busy():
            return
        for iid, item in self._items.items():
            item["checked"] = not item["checked"]
            self.tree.set(iid, "check", "☑" if item["checked"] else "☐")
        self._update_counts()

    def _toggle(self, iid: str) -> None:
        item = self._items.get(iid)
        if item:
            item["checked"] = not item["checked"]
            self.tree.set(iid, "check", "☑" if item["checked"] else "☐")
            self._update_counts()

    def _on_tree_click(self, event) -> str | None:
        if self.tree.identify("region", event.x, event.y) == "cell" and self.tree.identify_column(event.x) == "#1":
            iid = self.tree.identify_row(event.y)
            if iid and not self._busy():
                self.tree.selection_set(iid)
                self.tree.focus(iid)
                self._toggle(iid)
                return "break"
        return None

    def _on_space(self, _event) -> str:
        if not self._busy():
            for iid in self.tree.selection():
                self._toggle(iid)
        return "break"

    def _remove_selected(self) -> None:
        if self._busy():
            return
        selection = self.tree.selection()
        if not selection:
            return
        remove_current = False
        for iid in selection:
            item = self._items.pop(iid, None)
            if not item:
                continue
            self._iid_by_path.pop(item["path"], None)
            self.tree.delete(iid)
            if item["path"] == self._path:
                remove_current = True
        if remove_current:
            self._path = None
            self._info = {}
            self._frame = None
            self._result = None
            self.info_var.set("Chưa chọn video")
            self.orig_btn.configure(state="disabled")
            self._render()
        self._update_counts()

    # --------------------------------------------------------------- Video
    def _load_selected(self) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        item = self._items.get(selection[0])
        if not item or item["path"] == self._path:
            return
        self._load_video(item["path"])

    def _load_video(self, path: str) -> None:
        item = self._items.get(self._iid_by_path.get(path, ""))
        info = (item or {}).get("info") or {}
        try:
            if not info:
                info = core.video_info(path)
            frame = core.read_video_frame(path, 0)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Không mở được video", str(exc))
            return
        self._path = path
        self._info = info
        self._frame = frame
        self._result = None
        self.seek.configure(to=max(0.1, info["duration"] or 0.1))
        self.seek_var.set(0)
        self._update_time(0)
        self.info_var.set(
            f"{os.path.basename(path)}  ·  {info['width']} × {info['height']}  ·  "
            f"{info['fps']:.2f} fps  ·  {self._fmt(info['duration'])}"
            + (f"  ·  xoay {info['rotation']}°" if info.get("rotation") else "")
        )
        self.orig_btn.configure(state="disabled")
        self._render()

    def _fmt(self, seconds: float) -> str:
        seconds = max(0, int(seconds or 0))
        return f"{seconds // 60}:{seconds % 60:02d}"

    def _update_time(self, value: float) -> None:
        self.time_var.set(f"{self._fmt(value)} / {self._fmt(self._info.get('duration', 0))}")

    def _on_seek_drag(self, value) -> None:
        self._update_time(float(value))

    def _seek_to(self, value: float) -> None:
        if not self._path:
            return
        try:
            self._frame = core.read_video_frame(self._path, float(value))
        except Exception as exc:  # noqa: BLE001
            self.status_var.set(f"Không đọc được khung hình: {exc}")
            return
        self._result = None
        self.orig_btn.configure(state="disabled")
        self._render()

    # --------------------------------------------------------------- Vùng
    def _refresh_boxes(self) -> None:
        self.box_list.delete(0, "end")
        for index, (x0, y0, x1, y1) in enumerate(self._boxes, 1):
            self.box_list.insert(
                "end",
                f"{index}.  {x0 * 100:.1f}% , {y0 * 100:.1f}%  →  {x1 * 100:.1f}% , {y1 * 100:.1f}%",
            )

    def _remove_box(self) -> None:
        selection = self.box_list.curselection()
        if not selection:
            return
        del self._boxes[selection[0]]
        self._refresh_boxes()
        self._render()

    def _clear_boxes(self) -> None:
        self._boxes.clear()
        self._refresh_boxes()
        self._render()

    # -------------------------------------------------------------- Canvas
    def _render(self) -> None:
        self.canvas.delete("all")
        image = self._result or self._frame
        if image is None:
            self.canvas.create_text(
                max(200, self.canvas.winfo_width() // 2), 150,
                text="Thêm video để bắt đầu", fill="#64748b",
                font=("Segoe UI", 12),
            )
            return
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        if cw <= 1 or ch <= 1:
            cw, ch = 940, 290
        scale = min(cw / image.width, ch / image.height)
        dw, dh = max(1, int(image.width * scale)), max(1, int(image.height * scale))
        ox, oy = (cw - dw) // 2, (ch - dh) // 2
        self._view = (scale, ox, oy, dw, dh)
        self._photo = ImageTk.PhotoImage(image.resize((dw, dh), core.RESAMPLE))
        self.canvas.create_image(ox, oy, anchor="nw", image=self._photo)
        for index, (x0, y0, x1, y1) in enumerate(self._boxes):
            self.canvas.create_rectangle(
                ox + x0 * dw, oy + y0 * dh, ox + x1 * dw, oy + y1 * dh,
                outline=BOX_COLORS[index % len(BOX_COLORS)], width=2,
            )
        if self._drag:
            x0, y0, x1, y1 = self._drag
            self.canvas.create_rectangle(x0, y0, x1, y1, outline="#38bdf8", width=2, dash=(4, 3))

    def _on_press(self, event) -> None:
        if self._frame is None:
            return
        self._drag = (event.x, event.y, event.x, event.y)

    def _on_drag(self, event) -> None:
        if self._drag is None:
            return
        self._drag = (self._drag[0], self._drag[1], event.x, event.y)
        self._render()

    def _on_release(self, _event) -> None:
        if self._drag is None:
            return
        x0, y0, x1, y1 = self._drag
        self._drag = None
        if abs(x1 - x0) < 8 or abs(y1 - y0) < 8 or self._view is None:
            self._render()
            return
        box = self._norm(x0, y0, x1, y1)
        if box:
            self._boxes.append(box)
            self._refresh_boxes()
        self._render()

    def _norm(self, x0, y0, x1, y1):
        if self._view is None:
            return None
        _scale, ox, oy, dw, dh = self._view

        def clamp_x(value: float) -> float:
            return min(1.0, max(0.0, (value - ox) / dw))

        def clamp_y(value: float) -> float:
            return min(1.0, max(0.0, (value - oy) / dh))

        bx0, bx1 = sorted((clamp_x(x0), clamp_x(x1)))
        by0, by1 = sorted((clamp_y(y0), clamp_y(y1)))
        if bx1 - bx0 < 0.005 or by1 - by0 < 0.005:
            return None
        return (bx0, by0, bx1, by1)

    # ----------------------------------------------------------- Xem thử
    def _show_original(self) -> None:
        self._result = None
        self.orig_btn.configure(state="disabled")
        self._render()

    def _preview_frame(self) -> None:
        if self._frame is None:
            messagebox.showinfo("Chưa có video", "Hãy thêm và chọn video trước.")
            return
        if not self._boxes:
            messagebox.showinfo("Chưa có vùng", "Hãy kéo khung quanh logo trên khung hình trước.")
            return
        boxes = list(self._boxes)
        method = self._method()
        frame = self._frame
        feather = self.feather_var.get()
        self.status_var.set("Đang xử lý thử 1 khung…")
        self.preview_btn.configure(state="disabled")
        self.start_btn.configure(state="disabled")

        def work() -> None:
            try:
                image = core.remove_logos_on_image(
                    frame, boxes, radius=0, feather=feather, method=method
                )
                self._queue.put(("preview", image))
            except Exception as exc:  # noqa: BLE001
                self._queue.put(("preview_error", str(exc)))

        threading.Thread(target=work, daemon=True).start()
        self.after(120, self._poll)

    def _method(self) -> str:
        return METHOD_LABELS.get(self.method_var.get(), "auto")

    # ------------------------------------------------------------- Xử lý
    def _choose_output(self) -> None:
        initial = self.out_var.get().strip() or self._last_dir
        if not os.path.isdir(initial):
            initial = self._last_dir
        folder = filedialog.askdirectory(
            title="Chọn thư mục lưu video kết quả", initialdir=initial,
        )
        if folder:
            self.out_var.set(folder)

    def _open_output(self) -> None:
        folder = self.out_var.get().strip()
        if not folder or not os.path.isdir(folder):
            messagebox.showinfo("Chưa có thư mục", f"Thư mục chưa tồn tại:\n{folder}")
            return
        try:
            os.startfile(folder)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Không mở được", str(exc))

    def _start(self) -> None:
        if self._busy():
            return
        targets = [item["path"] for item in self._items.values() if item["checked"]]
        if not targets:
            messagebox.showinfo(
                "Chưa chọn video",
                "Hãy bấm “Thêm video…” (hoặc “Thêm thư mục…”) rồi tick ☑ video cần xóa.",
            )
            return
        if not self._boxes:
            messagebox.showinfo("Chưa có vùng", "Hãy kéo khung quanh logo trên khung hình trước.")
            return
        out_dir = self.out_var.get().strip()
        if not out_dir:
            messagebox.showinfo("Chưa có nơi lưu", "Hãy chọn thư mục lưu video kết quả.")
            return
        if os.path.splitext(out_dir)[1].lower() == ".mp4":
            out_dir = os.path.dirname(out_dir)
            self.out_var.set(out_dir)
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Không tạo được thư mục", str(exc))
            return
        method = self._method()
        if method == "lama" and not core.lama_installed():
            messagebox.showwarning(
                "Chưa cài AI LaMa",
                "Phương pháp AI LaMa cần cài thêm:\n\npip install -r requirements-ai.txt\n\n"
                "Hoặc chọn “Nhanh — inpainting cổ điển”.",
            )
            return

        jobs: list[tuple[str, str]] = []
        used: set[str] = set()
        for src in targets:
            stem = os.path.splitext(os.path.basename(src))[0]
            name = f"{stem}_daxoa.mp4"
            number = 2
            while os.path.normcase(os.path.join(out_dir, name)) in used:
                name = f"{stem}_daxoa ({number}).mp4"
                number += 1
            used.add(os.path.normcase(os.path.join(out_dir, name)))
            jobs.append((src, os.path.join(out_dir, name)))

        self._cancel.clear()
        self._set_busy(True)
        self.progress.configure(value=0, maximum=100)
        self.status_var.set(f"Đang chuẩn bị xóa logo cho {len(jobs)} video…")
        args = (
            jobs, list(self._boxes), method,
            self.feather_var.get(), VIDEO_CRF.get(self.quality_var.get(), 18),
            bool(self.audio_var.get()),
        )
        self._worker = threading.Thread(target=self._run_batch, args=args, daemon=True)
        self._worker.start()
        self.after(120, self._poll)

    def _run_batch(self, jobs, boxes, method, feather, crf, keep_audio) -> None:
        ok = 0
        failed: list[tuple[str, str]] = []
        cancelled = False
        total = len(jobs)
        try:
            if method != "fast" and core.get_lama() is None:
                self._queue.put(("status", "AI LaMa không khả dụng — dùng chế độ Nhanh"))
            for index, (src, dest) in enumerate(jobs, 1):
                if self._cancel.is_set():
                    cancelled = True
                    break
                name = os.path.basename(src)
                self._queue.put(("file_start", index, total, src, name))
                try:
                    result = core.remove_logo_video(
                        src, dest, boxes, method=method, feather=feather, crf=crf,
                        keep_audio=keep_audio,
                        progress=lambda n, t, speed, i=index, tt=total, nm=name: self._queue.put(
                            ("progress", n, t, speed, i, tt, nm)
                        ),
                        status=lambda text, i=index, tt=total, nm=name: self._queue.put(
                            ("file_status", i, tt, nm, text)
                        ),
                        cancel=self._cancel,
                    )
                except Exception as exc:  # noqa: BLE001
                    failed.append((src, str(exc)))
                    self._queue.put(("file_done", index, total, src, False, str(exc)))
                    continue
                if result.get("cancelled"):
                    cancelled = True
                    self._queue.put(("file_done", index, total, src, False, "đã hủy"))
                    break
                ok += 1
                self._queue.put(("file_done", index, total, src, True, result))
            self._queue.put(("batch_done", ok, total, failed, cancelled))
        except Exception as exc:  # noqa: BLE001
            self._queue.put(("error", str(exc)))

    def _cancel_run(self) -> None:
        self._cancel.set()
        self.status_var.set("Đang hủy…")

    def _set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        for button in self._tool_buttons:
            button.configure(state=state)
        self.start_btn.configure(state=state)
        self.preview_btn.configure(state=state)
        self.cancel_btn.configure(state="normal" if busy else "disabled")
        if not busy:
            self._update_counts()

    def _set_row_status(self, path: str, text: str, tag: str = "") -> None:
        iid = self._iid_by_path.get(path)
        if not iid:
            return
        self.tree.set(iid, "status", text)
        self.tree.item(iid, tags=(tag,) if tag else ())

    def _poll(self) -> None:
        stop = False
        try:
            while True:
                msg = self._queue.get_nowait()
                kind = msg[0]
                if kind == "file_start":
                    _, index, total, src, name = msg
                    self.progress.configure(value=0, maximum=100)
                    self.status_var.set(f"Video {index}/{total}: {name} — đang chuẩn bị…")
                    self._set_row_status(src, "Đang xử lý…", "working")
                elif kind == "progress":
                    _, done, total, speed, index, count, name = msg
                    total = total or 0
                    self.progress.configure(maximum=max(1, total), value=done)
                    eta = (total - done) / speed if speed > 0 and total else 0
                    self.status_var.set(
                        f"Video {index}/{count}: {name}  ·  {done}/{total} khung  ·  "
                        f"{speed:.1f} khung/s  ·  còn ~{self._fmt(eta)}"
                    )
                elif kind == "file_status":
                    _, index, count, name, text = msg
                    self.status_var.set(f"Video {index}/{count}: {name} — {text}")
                elif kind == "status":
                    self.status_var.set(msg[1])
                elif kind == "file_done":
                    _, index, total, src, success, payload = msg
                    if success:
                        self._set_row_status(src, "Xong", "done")
                    elif payload == "đã hủy":
                        self._set_row_status(src, "Đã hủy", "error")
                    else:
                        self._set_row_status(src, "Lỗi", "error")
                elif kind == "preview":
                    self._result = msg[1]
                    self.orig_btn.configure(state="normal")
                    self._render()
                    self._set_busy(False)
                    self.status_var.set("Xem thử xong — ưng ý thì bấm “Bắt đầu xóa”.")
                    stop = True
                elif kind == "preview_error":
                    self._set_busy(False)
                    self.status_var.set(f"Lỗi xem thử: {msg[1]}")
                    messagebox.showerror("Lỗi xem thử", msg[1])
                    stop = True
                elif kind == "batch_done":
                    _, ok_count, total, failed, cancelled = msg
                    self._worker = None
                    self._set_busy(False)
                    out_dir = self.out_var.get().strip()
                    if cancelled:
                        self.status_var.set(f"Đã hủy — xong {ok_count}/{total} video.")
                        messagebox.showinfo(
                            "Đã hủy", f"Đã hủy. Xong {ok_count}/{total} video.",
                        )
                    else:
                        self.progress.configure(value=self.progress["maximum"])
                        self.status_var.set(f"Xong {ok_count}/{total} video → {out_dir}")
                        text = f"Đã xóa logo xong {ok_count}/{total} video.\n\nLưu tại:\n{out_dir}"
                        if failed:
                            text += "\n\nVideo bị lỗi:\n" + "\n".join(
                                f"• {os.path.basename(src)}: {err}" for src, err in failed[:6]
                            )
                            if len(failed) > 6:
                                text += f"\n… và {len(failed) - 6} video khác."
                            messagebox.showwarning("Hoàn tất (có lỗi)", text)
                        else:
                            messagebox.showinfo("Hoàn tất", text)
                    stop = True
                elif kind == "error":
                    self._worker = None
                    self._set_busy(False)
                    self.status_var.set(f"Lỗi: {msg[1]}")
                    messagebox.showerror("Lỗi xử lý video", msg[1])
                    stop = True
        except queue.Empty:
            pass
        if not stop:
            self.after(120, self._poll)

    def _on_close(self) -> None:
        if self._busy():
            if not messagebox.askyesno("Đang xử lý", "Video đang được xử lý. Hủy và thoát?"):
                return
            self._cancel.set()
        self.destroy()

VIDEO_CRF = {
    "Cao (CRF 16)": 16,
    "Chuẩn (CRF 18)": 18,
    "Nhẹ (CRF 23)": 23,
}


class LogoRemoverApp(tk.Tk):
    """Cửa sổ duy nhất: xóa logo / watermark và lật – xoay ảnh."""

    def __init__(self, initial_folder: str | None = None) -> None:
        super().__init__()
        self.title("Xóa logo & lật ảnh")
        self.configure(bg="#f1f5f9")

        # Cửa sổ mở cao để ảnh xem trước to; nội dung dài hơn thì trang tự cuộn.
        self.remover = RemoverWindow(self, initial_folder=initial_folder or APP_DIR)
        self.remover.pack(fill="both", expand=True)
        self.bind("<MouseWheel>", self.remover._on_mousewheel)
        self.bind("<Configure>", self._on_resize)
        self.remover.on_show(APP_DIR)  # nạp AI (LaMa) ở luồng nền

        need_h = (self.remover._body.winfo_reqheight()
                  + self.remover._scroll_canvas.winfo_reqheight() + 8)
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        header_h = self.winfo_reqheight() - need_h
        width = max(900, min(1220, screen_w - 80))
        # mở cửa sổ đủ cao để ảnh xem trước to (mọi chức năng vẫn hiện đủ, không phải cuộn)
        height = max(700, min(780, screen_h - 60))
        self.geometry(f"{width}x{height}")
        self.minsize(880, 690)
        self.after(300, self._fit_window)
    # ------------------------------------------------------------- Kích thước
    def _on_resize(self, event=None) -> None:
        """Người dùng đổi kích thước cửa sổ -> tự canh lại cho vừa một màn hình."""
        if event is not None and event.widget is not self:
            return
        w = self.remover
        if self.winfo_width() == getattr(w, "_last_w", -1) and \
           self.winfo_height() == getattr(w, "_last_h", -1):
            return
        w._last_w, w._last_h = self.winfo_width(), self.winfo_height()
        w._auto_fit = True
        w._schedule_render()

    def _fit_window(self, attempts: int = 0) -> None:
        """Ảnh xem trước nay được ưu tiên to nên KHÔNG nới cửa sổ nữa.

        Giữ nguyên kích thước người dùng chọn; nếu nội dung dài hơn thì trang tự cuộn
        (người dùng đã chấp nhận kéo xuống để ảnh xem trước lớn hơn).
        """
        self.remover._auto_fit = False

    def _on_close(self) -> None:
        if self.remover._worker and self.remover._worker.is_alive():
            if not messagebox.askyesno(
                "Đang xử lý", "Ảnh đang được xóa. Bạn có chắc muốn thoát?"
            ):
                return
            self.remover._cancel.set()
        self.destroy()


# ==========================================================================
# CHẠY
# ==========================================================================
def _attach_console() -> None:
    """Bản .exe đóng gói bằng ``--windowed`` không có console riêng.

    Khi người dùng gọi bằng dòng lệnh, gắn vào console của cmd/PowerShell để
    các dòng ``print`` vẫn hiện ra (chạy bằng bấm đúp thì bỏ qua).
    """
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    try:
        import ctypes

        if not ctypes.windll.kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
            return
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
        sys.stderr = sys.stdout
    except Exception:  # noqa: BLE001
        pass


def main() -> None:
    """Mở giao diện xóa logo; nếu có tham số dòng lệnh thì chạy chế độ CLI."""
    argv = sys.argv[1:]
    if argv:
        _attach_console()
    if argv and argv[0] in ("remove", "xoa-logo", "xoa"):
        sys.argv = [sys.argv[0]] + argv[1:]
        raise SystemExit(run_remove_cli(_remove_parser().parse_args()))
    if argv and argv[0] in ("flip", "lat", "lat-anh", "xoay"):
        sys.argv = [sys.argv[0]] + argv[1:]
        raise SystemExit(run_flip_cli(_flip_parser().parse_args()))
    if argv and argv[0] in ("video", "xoa-video", "video-xoa"):
        sys.argv = [sys.argv[0]] + argv[1:]
        raise SystemExit(run_video_cli(_video_parser().parse_args()))
    if argv:
        print(
            "Tham số không hợp lệ.\n"
            "  python watermark_tool.py                                     -> mở giao diện\n"
            '  python watermark_tool.py remove -i ... --box "x0,y0,x1,y1"\n'
            '  python watermark_tool.py flip  -i ... --mode ngang\n'
            '  python watermark_tool.py video -i ... --box "x0,y0,x1,y1"',
            file=sys.stderr,
        )
        raise SystemExit(2)

    app = LogoRemoverApp()
    app.protocol("WM_DELETE_WINDOW", app._on_close)
    app.mainloop()


if __name__ == "__main__":
    main()
