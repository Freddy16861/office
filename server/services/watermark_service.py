"""
Watermark Service
矢量水印无损擦除 (PDF Redaction) 与扫描件公章图像修复 (Inpainting)
"""

import os
from typing import Dict, Any, List, Optional
import pymupdf
import cv2
import numpy as np


class WatermarkService:
    @staticmethod
    def remove_text_watermark_vector(
        input_path: str,
        output_path: str,
        keywords: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """矢量文本水印无损剔除"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        doc = pymupdf.open(input_path)
        removed_count = 0
        
        for page in doc:
            text_instances = []
            if keywords:
                for kw in keywords:
                    matches = page.search_for(kw)
                    text_instances.extend(matches)
            
            for rect in text_instances:
                page.add_redact_annot(rect, fill=False)
                removed_count += 1
                
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE)
            
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        doc.save(output_path, garbage=4, deflate=True)
        doc.close()
        
        return {
            "output_path": output_path,
            "removed_instances": removed_count
        }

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
