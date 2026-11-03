"""
Format Convert Service
高保真格式互转：
- PDF -> Word (.docx)
- PDF -> Excel (.xlsx) (表格提取与结构还原)
- PDF -> PPT (.pptx) (幻灯片重建)
- PDF -> 拼接长图 (.png) (手机端无缝长图分享)
- PDF -> 文本提取 (.txt)
"""

import os
from pathlib import Path
from typing import Dict, Any, Optional
import pymupdf
import openpyxl
from pptx import Presentation
from pptx.util import Inches, Pt
from pdf2docx import Converter
import pdfplumber


class ConvertService:
    @staticmethod
    def pdf_to_docx(input_path: str, output_path: str, start_page: Optional[int] = None, end_page: Optional[int] = None,
                    mode: str = "auto") -> Dict[str, Any]:
        """PDF 转 Word (.docx)。扫描件（页面只有图片）自动走 OCR，输出可编辑文字而不是一张图片。
        mode: auto 自动判断 / layout 按原版式 / ocr 强制识别文字"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        s_page = start_page - 1 if start_page is not None else 0
        e_page = end_page if end_page is not None else None

        from server.services.ocr_service import OCRService
        use_ocr = mode == "ocr" or (mode == "auto" and OCRService.pdf_is_scanned(input_path, s_page, e_page))
        if use_ocr:
            with pymupdf.open(input_path) as doc:
                last = min(e_page if e_page is not None else len(doc), len(doc))
            res = OCRService.recognize_pdf(input_path, pages=list(range(s_page, last)))
            OCRService.export_ocr_to_docx(res["pages"], output_path)
            method = "ocr"
        else:
            cv = Converter(input_path)
            try:
                cv.convert(output_path, start=s_page, end=e_page)
            finally:
                cv.close()
            method = "layout"

        return {
            "output_path": output_path,
            "file_size": os.path.getsize(output_path),
            "method": method,
        }

    @staticmethod
    def pdf_to_xlsx(input_path: str, output_path: str) -> Dict[str, Any]:
        """PDF 提取表格并转为 Excel (.xlsx)"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        wb = openpyxl.Workbook()
        ws_default = wb.active
        ws_default.title = "第1页表格"
        
        table_count = 0
        with pdfplumber.open(input_path) as pdf:
            for page_idx, page in enumerate(pdf.pages):
                tables = page.extract_tables()
                if not tables:
                    continue
                
                sheet_title = f"第{page_idx+1}页"
                if page_idx == 0:
                    ws = ws_default
                    ws.title = sheet_title
                else:
                    ws = wb.create_sheet(title=sheet_title)
                    
                current_row = 1
                for t in tables:
                    table_count += 1
                    for row in t:
                        for col_idx, cell_value in enumerate(row):
                            ws.cell(row=current_row, column=col_idx + 1, value=cell_value or "")
                        current_row += 1
                    current_row += 2  # 表格之间空行隔开

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        wb.save(output_path)
        return {
            "output_path": output_path,
            "table_count": table_count,
            "file_size": os.path.getsize(output_path)
        }

    @staticmethod
    def pdf_to_pptx(input_path: str, output_path: str, dpi: int = 150) -> Dict[str, Any]:
        """PDF 转 PPT (.pptx) - 高保真幻灯片输出"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        doc = pymupdf.open(input_path)
        prs = Presentation()
        # 移除默认的母版空白占位
        blank_slide_layout = prs.slide_layouts[6]
        
        # 统一设置 16:9 尺寸 (10 x 5.625 英寸)
        prs.slide_width = Inches(10)
        prs.slide_height = Inches(5.625)
        
        temp_img_dir = Path(output_path).parent / "ppt_temp"
        os.makedirs(temp_img_dir, exist_ok=True)
        
        zoom = dpi / 72.0
        mat = pymupdf.Matrix(zoom, zoom)
        
        for i, page in enumerate(doc):
            pix = page.get_pixmap(matrix=mat)
            img_path = temp_img_dir / f"slide_{i}.png"
            pix.save(str(img_path))
            
            slide = prs.slides.add_slide(blank_slide_layout)
            slide.shapes.add_picture(str(img_path), Inches(0), Inches(0), width=prs.slide_width, height=prs.slide_height)
            
            # 清理临时切图
            try:
                os.remove(img_path)
            except Exception:
                pass
                
        doc.close()
        try:
            os.rmdir(temp_img_dir)
        except Exception:
            pass
            
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        prs.save(output_path)
        return {"output_path": output_path, "slides_count": len(prs.slides)}

    @staticmethod
    def pdf_to_long_image(input_path: str, output_path: str, dpi: int = 150) -> Dict[str, Any]:
        """将 PDF 多页无缝垂直拼接为单张超清长图 (长图分享)"""
        from PIL import Image
        import io
        
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        doc = pymupdf.open(input_path)
        images = []
        total_height = 0
        max_width = 0
        
        zoom = dpi / 72.0
        mat = pymupdf.Matrix(zoom, zoom)
        
        for page in doc:
            pix = page.get_pixmap(matrix=mat)
            img_data = pix.tobytes("png")
            img = Image.open(io.BytesIO(img_data))
            images.append(img)
            total_height += img.height
            if img.width > max_width:
                max_width = img.width
                
        doc.close()
        
        # 拼接大图
        long_image = Image.new("RGB", (max_width, total_height), (255, 255, 255))
        y_offset = 0
        for img in images:
            # 居中贴入
            x_offset = (max_width - img.width) // 2
            long_image.paste(img, (x_offset, y_offset))
            y_offset += img.height
            
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        long_image.save(output_path, "PNG", optimize=True)
        
        return {
            "output_path": output_path,
            "width": max_width,
            "height": total_height,
            "page_count": len(images)
        }

    @staticmethod
    def pdf_to_txt(input_path: str, output_path: str) -> Dict[str, Any]:
        """提取 PDF 全部文本为 .txt；没有文字层的扫描页自动 OCR"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")

        from server.services.ocr_service import OCRService
        full_text = []
        ocr_pages = 0
        with pymupdf.open(input_path) as doc:
            for i, page in enumerate(doc):
                if OCRService.page_needs_ocr(page):
                    text = OCRService.recognize_page(page)["full_text"]
                    ocr_pages += 1
                else:
                    text = page.get_text()
                full_text.append(f"--- 第 {i+1} 页 ---\n" + text.strip())

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write("\n\n".join(full_text))

        return {
            "output_path": output_path,
            "char_count": sum(len(t) for t in full_text),
            "ocr_pages": ocr_pages,
        }
