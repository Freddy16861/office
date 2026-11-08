"""
Watermark Service
扫描图片的红色印章修复 (Inpainting)。文档去水印见 doc_watermark 包。
"""

import os
from typing import Dict, Any
import cv2
import numpy as np


class WatermarkService:
    @staticmethod
    def remove_red_stamp_image(input_img_path: str, output_img_path: str) -> Dict[str, Any]:
        """扫描件红色印章修复"""
        if not os.path.exists(input_img_path):
            raise FileNotFoundError(f"图像不存在: {input_img_path}")
            
        # cv2.imread / imwrite 在 Windows 上不支持中文路径，改用字节编解码
        img = cv2.imdecode(np.fromfile(input_img_path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("无法解码图像")
            
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        
        lower_red1 = np.array([0, 50, 50])
        upper_red1 = np.array([10, 255, 255])
        lower_red2 = np.array([160, 50, 50])
        upper_red2 = np.array([180, 255, 255])
        
        mask1 = cv2.inRange(hsv, lower_red1, upper_red1)
        mask2 = cv2.inRange(hsv, lower_red2, upper_red2)
        red_mask = cv2.bitwise_or(mask1, mask2)
        
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        dilated_mask = cv2.dilate(red_mask, kernel, iterations=1)
        restored = cv2.inpaint(img, dilated_mask, inpaintRadius=3, flags=cv2.INPAINT_NS)
        
        os.makedirs(os.path.dirname(os.path.abspath(output_img_path)), exist_ok=True)
        ext = os.path.splitext(output_img_path)[1] or ".png"
        ok, buf = cv2.imencode(ext, restored)
        if not ok:
            raise ValueError("修复后的图片编码失败")
        buf.tofile(output_img_path)
        
        return {"output_path": output_img_path}
