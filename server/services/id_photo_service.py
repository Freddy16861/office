"""
证件照：换底色 + 按规格裁剪 + 排版到 6 寸相纸
- 找人脸：OpenCV 自带的 Haar 人脸检测（不用下载模型）。
- 抠人像：GrabCut，用人脸位置给出「肯定是人 / 肯定是背景」的种子；背景是纯色墙或幕布时效果最好，
  复杂背景、碎发边缘可能有残留。边缘做了羽化，合成后不会有明显锯齿。
- 裁剪：按常见证件照比例，头顶留白约 8%，头部（头顶到下巴）约占照片高度 60%。
输出 300 dpi 的 JPG。
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional, Tuple

import cv2
import numpy as np

DPI = 300
# 规格：宽 × 高（毫米）
SIZES: Dict[str, Tuple[float, float]] = {
    "one_inch": (25, 35),        # 一寸
    "small_one_inch": (22, 32),  # 小一寸（驾驶证、身份证常用）
    "two_inch": (35, 49),        # 二寸
    "small_two_inch": (35, 45),  # 小二寸（护照、签证常用）
}
COLORS: Dict[str, Tuple[int, int, int]] = {  # BGR
    "white": (255, 255, 255),
    "blue": (219, 142, 67),   # #438EDB
    "red": (0, 0, 255),
    "gray": (230, 230, 230),
}
SHEET_PX = (int(6 * DPI), int(4 * DPI))  # 6 寸相纸横放：6 × 4 英寸


class PhotoError(Exception):
    """用户能看懂的失败"""


def _mm_px(mm: float) -> int:
    return int(round(mm / 25.4 * DPI))


def detect_face(img: np.ndarray) -> Optional[Tuple[int, int, int, int]]:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.equalizeHist(gray)
    h, w = gray.shape
    best = None
    for name in ("haarcascade_frontalface_default.xml", "haarcascade_frontalface_alt2.xml"):
        path = Path(cv2.data.haarcascades) / name
        if not path.exists():
            continue
        cascade = cv2.CascadeClassifier(str(path))
        faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(max(40, w // 12), max(40, w // 12)))
        for f in faces:
            if best is None or f[2] * f[3] > best[2] * best[3]:
                best = tuple(int(v) for v in f)
        if best is not None:
            break
    return best


def person_mask(img: np.ndarray, face: Tuple[int, int, int, int]) -> np.ndarray:
    """返回 0~1 的人像透明度"""
    h, w = img.shape[:2]
    scale = min(1.0, 900 / max(h, w))
    small = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else img.copy()
    sh, sw = small.shape[:2]
    fx, fy, fw, fh = [v * scale for v in face]

    mask = np.full((sh, sw), cv2.GC_PR_BGD, np.uint8)
    # 可能是人：头部到下方的躯干范围
    px0, px1 = int(max(0, fx - fw * 1.3)), int(min(sw, fx + fw * 2.3))
    py0 = int(max(0, fy - fh * 0.75))
    mask[py0:, px0:px1] = cv2.GC_PR_FGD
    # 肯定是人：脸的中间（脖子只作「可能是人」，免得把领口露出的背景也留下）
    mask[int(fy + fh * 0.15):int(fy + fh * 0.9), int(fx + fw * 0.2):int(fx + fw * 0.8)] = cv2.GC_FGD
    # 肯定是背景：头顶以上和左右两侧的边条
    border = max(2, int(min(sh, sw) * 0.02))
    mask[:border, :] = cv2.GC_BGD
    top_bg = int(max(0, fy - fh * 0.85))
    if top_bg > border:
        mask[:top_bg, :] = cv2.GC_BGD
    mask[:int(fy + fh), :border] = cv2.GC_BGD
    mask[:int(fy + fh), sw - border:] = cv2.GC_BGD

    # 背景是纯色时，和四角颜色接近的像素也作为背景提示
    corners = np.concatenate([small[:border * 3, :border * 3].reshape(-1, 3), small[:border * 3, -border * 3:].reshape(-1, 3)])
    bg_color = np.median(corners, axis=0)
    if corners.std(axis=0).mean() < 18:
        lab_img = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
        lab_bg = cv2.cvtColor(bg_color.reshape(1, 1, 3).astype(np.uint8), cv2.COLOR_BGR2LAB).astype(np.float32)[0, 0]
        dist = np.linalg.norm(lab_img - lab_bg, axis=2)
        near = (dist < 12) & (mask == cv2.GC_PR_FGD)
        mask[near] = cv2.GC_PR_BGD

    bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    cv2.grabCut(small, mask, None, bgd, fgd, 5, cv2.GC_INIT_WITH_MASK)
    fg = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    # 只留和脸连在一起的最大块，去掉零星噪点；填小洞
    n, labels, stats, _ = cv2.connectedComponentsWithStats(fg, 8)
    if n > 1:
        cx, cy = int(fx + fw / 2), int(fy + fh / 2)
        keep = labels[min(cy, sh - 1), min(cx, sw - 1)]
        if keep == 0:
            keep = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        keeps = {keep}
        # 身体和头之间可能被领口阴影隔开：脸下方的大块也保留
        for i in range(1, n):
            x, y, w_, h_, area = stats[i]
            if area >= 0.02 * sh * sw and y + h_ > fy + fh and x < fx + fw * 2.3 and x + w_ > fx - fw * 1.3:
                keeps.add(i)
        fg = np.where(np.isin(labels, list(keeps)), 255, 0).astype(np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    if scale < 1:
        fg = cv2.resize(fg, (w, h), interpolation=cv2.INTER_LINEAR)
    # 羽化边缘
    k = max(3, int(min(h, w) * 0.006) | 1)
    alpha = cv2.GaussianBlur(fg, (k, k), 0).astype(np.float32) / 255.0
    return alpha


def compose(img: np.ndarray, alpha: np.ndarray, color: Tuple[int, int, int]) -> np.ndarray:
    bg = np.empty_like(img)
    bg[:] = color
    a = alpha[..., None]
    out = img.astype(np.float32) * a + bg.astype(np.float32) * (1 - a)
    return np.clip(out, 0, 255).astype(np.uint8)


def crop_to_size(img: np.ndarray, face: Tuple[int, int, int, int], size_mm: Tuple[float, float],
                 color: Tuple[int, int, int]) -> np.ndarray:
    fx, fy, fw, fh = face
    tw, th = _mm_px(size_mm[0]), _mm_px(size_mm[1])
    head_top = fy - fh * 0.45
    chin = fy + fh * 1.08
    crop_h = (chin - head_top) / 0.60
    crop_w = crop_h * tw / th
    top = head_top - crop_h * 0.08
    left = fx + fw / 2 - crop_w / 2
    # 超出原图的部分用底色补
    pad = int(max(crop_w, crop_h))
    padded = cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=color)
    x0, y0 = int(round(left + pad)), int(round(top + pad))
    x1, y1 = int(round(left + crop_w + pad)), int(round(top + crop_h + pad))
    region = padded[max(0, y0):y1, max(0, x0):x1]
    return cv2.resize(region, (tw, th), interpolation=cv2.INTER_AREA if region.shape[0] > th else cv2.INTER_CUBIC)


def sheet(photo: np.ndarray) -> Tuple[np.ndarray, int]:
    """排到 6 寸相纸上，照片间留 2 mm，画浅灰裁切线"""
    W, H = SHEET_PX
    ph, pw = photo.shape[:2]
    gap = _mm_px(2)
    margin = _mm_px(3)
    cols = max(1, (W - 2 * margin + gap) // (pw + gap))
    rows = max(1, (H - 2 * margin + gap) // (ph + gap))
    out = np.full((H, W, 3), 255, np.uint8)
    used_w = cols * pw + (cols - 1) * gap
    used_h = rows * ph + (rows - 1) * gap
    ox, oy = (W - used_w) // 2, (H - used_h) // 2
    for r in range(rows):
        for c in range(cols):
            x, y = ox + c * (pw + gap), oy + r * (ph + gap)
            out[y:y + ph, x:x + pw] = photo
            cv2.rectangle(out, (x - 1, y - 1), (x + pw, y + ph), (200, 200, 200), 1)
    return out, rows * cols


class IdPhotoService:
    @staticmethod
    def make(input_path: str, output_path: str, size: str = "one_inch", background: str = "white",
             layout: str = "single", face: Optional[Tuple[int, int, int, int]] = None) -> Dict:
        if size not in SIZES:
            raise PhotoError("不支持的证件照规格")
        if background not in COLORS:
            raise PhotoError("不支持的底色")
        img = cv2.imdecode(np.fromfile(input_path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise PhotoError("图片读不出来，文件可能已损坏")
        # 太大的照片先缩小，速度更快
        if max(img.shape[:2]) > 2400:
            s = 2400 / max(img.shape[:2])
            img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        if face is None:
            face = detect_face(img)
        if face is None:
            raise PhotoError("没有找到人脸。请用正面、光线均匀、五官清晰的照片，人脸不要太小。")
        color = COLORS[background]
        alpha = person_mask(img, face)
        composed = compose(img, alpha, color)
        photo = crop_to_size(composed, face, SIZES[size], color)
        count = 1
        result = photo
        if layout == "sheet":
            result, count = sheet(photo)
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        ok, buf = cv2.imencode(".jpg", result, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if not ok:
            raise PhotoError("保存图片失败")
        data = _set_jpeg_dpi(buf.tobytes(), DPI)
        Path(output_path).write_bytes(data)
        return {"width": int(result.shape[1]), "height": int(result.shape[0]), "count": count,
                "size_mm": list(SIZES[size])}


def _set_jpeg_dpi(data: bytes, dpi: int) -> bytes:
    """把 JFIF 头里的分辨率写成 dpi，打印时尺寸才准"""
    i = data.find(b"JFIF\x00")
    if i < 0:
        return data
    b = bytearray(data)
    b[i + 7] = 1  # 单位：英寸
    b[i + 8:i + 10] = dpi.to_bytes(2, "big")
    b[i + 10:i + 12] = dpi.to_bytes(2, "big")
    return bytes(b)
