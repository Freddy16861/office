"""
OCR Service
底座：RapidOCR (ONNXRuntime) 离线神经网络推理与 Word 排版导出
"""

import os
from typing import Dict, Any, List, Union
import numpy as np
import cv2
import pymupdf
from docx import Document
from rapidocr_onnxruntime import RapidOCR


class OCRService:
    _instance = None

    @classmethod
    def get_ocr(cls) -> RapidOCR:
        if cls._instance is None:
            cls._instance = RapidOCR()
        return cls._instance

    @classmethod
    def recognize_image(cls, image_input: Union[str, np.ndarray, bytes]) -> Dict[str, Any]:
        """识别图片中文字"""
        engine = cls.get_ocr()
        
        if isinstance(image_input, bytes):
            nparr = np.frombuffer(image_input, np.uint8)
            img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        elif isinstance(image_input, str):
            # cv2.imread 在 Windows 上无法读取中文路径，改为字节解码
            img = cv2.imdecode(np.fromfile(image_input, dtype=np.uint8), cv2.IMREAD_COLOR)
        else:
            img = image_input

        if img is None:
            raise ValueError("无法解码该图像")

        result, elapse_list = engine(img)
        lines = []
        full_text = []

        if result:
            for item in result:
                box, text, score = item[0], item[1], item[2]
                lines.append({
                    "text": text,
                    "confidence": round(float(score), 4),
                    "box": [[int(pt[0]), int(pt[1])] for pt in box]
                })
                full_text.append(text)

        return {
            "full_text": "\n".join(full_text),
            "line_count": len(lines),
            "lines": lines,
            "elapses": elapse_list if elapse_list else []
        }

    @classmethod
    def recognize_pdf(cls, pdf_path: str, max_pages: int = 30) -> Dict[str, Any]:
        """扫描件 PDF 逐页 OCR"""
        if not os.path.exists(pdf_path):
            raise FileNotFoundError(f"文件不存在: {pdf_path}")
            
        doc = pymupdf.open(pdf_path)
        total = min(len(doc), max_pages)
        pages_result = []

        for i in range(total):
            page = doc[i]
            pix = page.get_pixmap(dpi=200)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape((pix.height, pix.width, pix.n))
            if pix.n == 4:
                img = cv2.cvtColor(img, cv2.COLOR_RGBA2BGR)
            elif pix.n == 3:
                img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)

            res = cls.recognize_image(img)
            pages_result.append({
                "page": i + 1,
                "text": res["full_text"],
                "lines": res["lines"]
            })

        doc.close()
        return {
            "total_processed_pages": total,
            "pages": pages_result
        }

    @classmethod
    def export_ocr_to_docx(cls, ocr_pages: List[Dict[str, Any]], output_path: str) -> str:
        """OCR 结果排版输出为 Word"""
        doc = Document()
        
        for p in ocr_pages:
            p_num = p.get("page", 1)
            p_text = p.get("text", "")
            
            h = doc.add_heading(f"第 {p_num} 页识别内容", level=2)
            h.style.font.name = "Microsoft YaHei"
            
            for line in p_text.split("\n"):
                if line.strip():
                    para = doc.add_paragraph(line.strip())
                    para.style.font.name = "Microsoft YaHei"
                    
            doc.add_page_break()

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        doc.save(output_path)
        return output_path
