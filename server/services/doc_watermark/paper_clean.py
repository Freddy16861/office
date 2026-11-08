"""扫描页去水印：把水印变回纸色，压在水印下的深色文字原样保留（不用模型，只用 OpenCV）。

AI 修补会把水印下的正文重画成看着像、其实错误的字。纸面的背景是已知的：用比笔画宽的
中值滤波估出「纸 + 水印」的底色，再做平场校正，水印就变回纸色；深色文字被保留并去掉
水印的色调。选区里比文字浅的痕迹（细字水印）变成周围的纸色；不透明的标志则用同纹理的
纸色填充。输入输出都是 RGB。
"""

from __future__ import annotations

import cv2
import numpy as np


def _stroke_width(gray: np.ndarray, outside: np.ndarray, paper: float) -> float:
    """选区外深色文字的典型笔画宽度（像素）。"""
    ink = ((gray < 0.6 * paper) & outside).astype(np.uint8)
    if ink.sum() < 50:
        return 3.0
    dist = cv2.distanceTransform(ink, cv2.DIST_L2, 3)
    ridge = dist[(dist >= cv2.dilate(dist, np.ones((3, 3), np.uint8))) & (dist > 0)]
    return float(np.clip(2 * np.median(ridge), 1.5, 12)) if ridge.size else 3.0


def clean_page(rgb: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """清除布尔选区 `mask` 内的水印；选区外的像素不变。"""
    img = rgb.astype(np.float32)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    outside = ~mask
    sample = img[outside] if outside.sum() > 100 else img.reshape(-1, 3)
    light = sample[sample.mean(axis=1) >= np.percentile(sample.mean(axis=1), 50)]
    paper = np.median(light, axis=0)
    width = _stroke_width(gray, outside, float(paper.mean()))
    k = int(max(5, round(4 * width))) | 1
    background = cv2.medianBlur(rgb, k).astype(np.float32)
    # 没有水印时这里该是什么样：把选区外的底色带进来，水印穿过的灰色表格行、色块才能保持原色。
    # 闭运算去掉比核细的一切（文字和水印笔画），保留大面积色块。
    paper_only = cv2.morphologyEx(rgb, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    surround = cv2.inpaint(paper_only, mask.astype(np.uint8) * 255, max(3, k // 2), cv2.INPAINT_TELEA).astype(np.float32)
    ratio = img / np.maximum(background, 1.0)
    level = ratio.mean(axis=2, keepdims=True)
    # 文字保留相对底色的深度，但去掉水印的色调。
    flat = np.where(level < 0.75, level * surround, ratio * surround)
    # 细字水印和正文一样细，中值滤波去不掉；只有深色算内容，浅的变成周围底色，软过渡保留文字抗锯齿边缘。
    fade = np.clip((level - 0.55) / 0.25, 0, 1)
    flat = flat * (1 - fade) + surround * fade
    # 不透明标志完全遮住了下面的内容：用周围底色加纸张纹理填充。
    grain = float(np.clip(light.std(axis=0).mean(), 0, 12))
    count, labels = cv2.connectedComponents(mask.astype(np.uint8))
    far = np.abs(img - paper).max(axis=2) > 100
    noise = np.random.default_rng(0).normal(0, grain, img.shape[:2])[..., None]
    for c in range(1, count):
        part = labels == c
        if far[part].mean() >= 0.6:
            flat[part] = surround[part] + noise[part]
    result = np.clip(flat + 0.5, 0, 255).astype(np.uint8)
    return np.where(mask[..., None], result, rgb)
