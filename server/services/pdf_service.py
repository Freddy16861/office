"""
PDF Service
底座：PyMuPDF (fitz) 极速物理流与页面级无损操作
"""

import os
from typing import List, Optional, Tuple, Dict, Any
from pathlib import Path
import pymupdf


class PDFService:
    @staticmethod
    def merge_pdfs(file_paths: List[str], output_path: str) -> Dict[str, Any]:
        """多文档物理流合并"""
        if not file_paths:
            raise ValueError("至少需要提供一个 PDF 文件进行合并")
        
        merged_doc = pymupdf.open()
        total_pages = 0
        
        for path in file_paths:
            if not os.path.exists(path):
                raise FileNotFoundError(f"文件不存在: {path}")
            src_doc = pymupdf.open(path)
            total_pages += len(src_doc)
            merged_doc.insert_pdf(src_doc)
            src_doc.close()
            
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        merged_doc.save(output_path, garbage=4, deflate=True)
        merged_doc.close()
        
        return {
            "output_path": output_path,
            "total_pages": total_pages,
            "input_count": len(file_paths)
        }

    @staticmethod
    def split_pdf(input_path: str, output_dir: str, page_ranges: Optional[List[Tuple[int, int]]] = None) -> List[str]:
        """拆分 PDF 文件"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        os.makedirs(output_dir, exist_ok=True)
        src_doc = pymupdf.open(input_path)
        total = len(src_doc)
        output_files = []
        base_name = Path(input_path).stem
        
        if not page_ranges:
            for i in range(total):
                out_path = os.path.join(output_dir, f"{base_name}_第{i+1}页.pdf")
                new_doc = pymupdf.open()
                new_doc.insert_pdf(src_doc, from_page=i, to_page=i)
                new_doc.save(out_path, garbage=4, deflate=True)
                new_doc.close()
                output_files.append(out_path)
        else:
            for start, end in page_ranges:
                start_0 = max(0, start - 1)
                end_0 = min(total - 1, end - 1)
                if start_0 > end_0:
                    continue
                out_path = os.path.join(output_dir, f"{base_name}_范围{start}-{end}.pdf")
                new_doc = pymupdf.open()
                new_doc.insert_pdf(src_doc, from_page=start_0, to_page=end_0)
                new_doc.save(out_path, garbage=4, deflate=True)
                new_doc.close()
                output_files.append(out_path)
                
        src_doc.close()
        return output_files

    @staticmethod
    def extract_pages(input_path: str, output_path: str, page_indices: List[int]) -> Dict[str, Any]:
        """提取指定页码"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        src_doc = pymupdf.open(input_path)
        total = len(src_doc)
        new_doc = pymupdf.open()
        
        valid_pages = [p - 1 for p in page_indices if 1 <= p <= total]
        if not valid_pages:
            src_doc.close()
            raise ValueError("未包含任何有效的提取页码")
            
        for p in valid_pages:
            new_doc.insert_pdf(src_doc, from_page=p, to_page=p)
            
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        new_doc.save(output_path, garbage=4, deflate=True)
        new_doc.close()
        src_doc.close()
        
        return {
            "output_path": output_path,
            "extracted_pages_count": len(valid_pages)
        }

    @staticmethod
    def delete_pages(input_path: str, output_path: str, page_indices: List[int]) -> Dict[str, Any]:
        """删除指定页码"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        src_doc = pymupdf.open(input_path)
        total = len(src_doc)
        
        pages_to_delete = sorted(list(set([p - 1 for p in page_indices if 1 <= p <= total])), reverse=True)
        if len(pages_to_delete) >= total:
            src_doc.close()
            raise ValueError("不能删除文档的所有页面")
            
        for p in pages_to_delete:
            src_doc.delete_page(p)
            
        remaining = len(src_doc)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        src_doc.save(output_path, garbage=4, deflate=True)
        src_doc.close()
        
        return {
            "output_path": output_path,
            "deleted_count": len(pages_to_delete),
            "remaining_pages": remaining
        }

    @staticmethod
    def rotate_pages(input_path: str, output_path: str, angle: int = 90, page_indices: Optional[List[int]] = None) -> Dict[str, Any]:
        """顺时针旋转页面"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        src_doc = pymupdf.open(input_path)
        total = len(src_doc)
        target_pages = [p - 1 for p in page_indices if 1 <= p <= total] if page_indices else list(range(total))
        
        for p_idx in target_pages:
            page = src_doc[p_idx]
            page.set_rotation((page.rotation + angle) % 360)
            
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        src_doc.save(output_path, garbage=4, deflate=True)
        src_doc.close()
        
        return {
            "output_path": output_path,
            "rotated_count": len(target_pages),
            "angle": angle
        }

    @staticmethod
    def encrypt_pdf(input_path: str, output_path: str, user_pw: str, owner_pw: Optional[str] = None) -> Dict[str, Any]:
        """AES-256 加密"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        src_doc = pymupdf.open(input_path)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        
        perm = pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_COPY
        src_doc.save(
            output_path,
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            user_pw=user_pw,
            owner_pw=owner_pw or user_pw,
            permissions=perm
        )
        src_doc.close()
        return {"output_path": output_path}

    @staticmethod
    def decrypt_pdf(input_path: str, output_path: str, password: str) -> Dict[str, Any]:
        """永久移除已知密码保护"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        src_doc = pymupdf.open(input_path)
        if src_doc.is_encrypted:
            if not src_doc.authenticate(password):
                src_doc.close()
                raise PermissionError("密码错误，无法解密该 PDF")
                
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        src_doc.save(output_path, encryption=pymupdf.PDF_ENCRYPT_NONE)
        src_doc.close()
        return {"output_path": output_path}

    @staticmethod
    def remove_restrictions(input_path: str, output_path: str) -> Dict[str, Any]:
        """免密一键解除打印、复制、编辑限制（针对限制权限但无需打开密码的 PDF）"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        src_doc = pymupdf.open(input_path)
        if src_doc.is_encrypted:
            auth_res = src_doc.authenticate("")
            if auth_res <= 0:
                src_doc.close()
                raise PermissionError("该文档设置了强制打开密码，无法直接免密解除。请使用“找回打开密码”或输入已知密码。")
                
        clean_doc = pymupdf.open()
        clean_doc.insert_pdf(src_doc)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        clean_doc.save(output_path, encryption=pymupdf.PDF_ENCRYPT_NONE, garbage=4, deflate=True)
        page_count = len(clean_doc)
        clean_doc.close()
        src_doc.close()
        return {
            "output_path": output_path,
            "page_count": page_count,
            "message": "已成功解除打印、复制与页面编辑限制"
        }

    @staticmethod
    def crack_password(input_path: str, output_path: str, mode: str = "smart", hints: Optional[str] = None) -> Dict[str, Any]:
        """离线字典与纯数字尝试找回打开密码"""
        import time
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        src_doc = pymupdf.open(input_path)
        if not src_doc.is_encrypted:
            src_doc.close()
            return {
                "found": False,
                "password": None,
                "output_path": None,
                "attempts": 0,
                "elapsed_seconds": 0.0,
                "message": "文档本身并未设置打开密码，无需破解"
            }
            
        # 先测空密码（某些仅设置所有者密码的文档）
        if src_doc.authenticate("") > 0:
            os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
            src_doc.save(output_path, encryption=pymupdf.PDF_ENCRYPT_NONE)
            src_doc.close()
            return {
                "found": True,
                "password": "（无打开密码，仅含权限限制，已解除）",
                "output_path": output_path,
                "attempts": 1,
                "elapsed_seconds": 0.01,
                "message": "该文档仅设置了权限限制，无打开密码，已直接导出解除限制的文档"
            }

        candidates = []
        common_weak = [
            '123456', '12345678', '123456789', '888888', '666666', '000000', '111111',
            '123123', '5201314', '1234', '0000', '1111', '8888', '9999', '6666',
            '168168', '6688', '8866', '12345', '54321', '987654321', '1314',
            'admin', 'password', 'root', 'guest', '123456a', 'abc123', 'qwerty',
            'default', 'pass', 'test', '88888888', '66666666', '112233', '121212',
            '00000000', '123321', '654321', '1234567', 'password1', 'admin123'
        ]

        if mode == "digits4":
            candidates = [f"{i:04d}" for i in range(10000)]
        elif mode == "years":
            candidates = [str(y) for y in range(1950, 2031)]
            common_days = ['0101', '0102', '0501', '1001', '1231']
            for y in range(1980, 2010):
                for md in common_days:
                    candidates.append(f"{y}{md}")
        else:  # smart
            candidates.extend(common_weak)
            candidates.extend([str(y) for y in range(1970, 2031)])
            if hints:
                parts = [p.strip() for p in hints.replace(',', ' ').replace(';', ' ').split() if p.strip()]
                for p in parts:
                    candidates.append(p)
                    candidates.append(p.lower())
                    candidates.append(p.upper())
                    for suffix in ['123', '888', '666', '1', '12', '2024', '2025', '2026', '88', '!', '@']:
                        candidates.append(p + suffix)
                        candidates.append(p.lower() + suffix)

        dedup_candidates = []
        seen = set()
        for c in candidates:
            if c not in seen:
                seen.add(c)
                dedup_candidates.append(c)

        start_time = time.time()
        found_pwd = None
        count = 0

        for pwd in dedup_candidates:
            count += 1
            if src_doc.authenticate(pwd) > 0:
                found_pwd = pwd
                break

        elapsed = round(time.time() - start_time, 2)

        if found_pwd is not None:
            os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
            src_doc.save(output_path, encryption=pymupdf.PDF_ENCRYPT_NONE)
            src_doc.close()
            return {
                "found": True,
                "password": found_pwd,
                "output_path": output_path,
                "attempts": count,
                "elapsed_seconds": elapsed,
                "message": f"成功破解密码: {found_pwd}，已自动导出免密文档"
            }
        else:
            src_doc.close()
            return {
                "found": False,
                "password": None,
                "output_path": None,
                "attempts": count,
                "elapsed_seconds": elapsed,
                "message": f"已在本地尝试 {count} 组组合（耗时 {elapsed} 秒），未命中。请尝试输入已知密码，或提供包含线索的自定义字符。"
            }

    @staticmethod
    def add_watermark(input_path: str, output_path: str, text: str, font_size: int = 32, opacity: float = 0.25, color=(0.5, 0.5, 0.5), angle: float = 45.0) -> Dict[str, Any]:
        """添加倾斜半透明文字水印"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        src_doc = pymupdf.open(input_path)
        page_count = len(src_doc)
        
        for page in src_doc:
            rect = page.rect
            center_x = rect.width / 2
            center_y = rect.height / 2
            pt = pymupdf.Point(center_x - (len(text) * font_size * 0.3), center_y)
            
            page.insert_text(
                point=pt,
                text=text,
                fontsize=font_size,
                morph=(pt, pymupdf.Matrix(float(angle))),
                color=color,
                stroke_opacity=opacity,
                fill_opacity=opacity
            )
            
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        src_doc.save(output_path, garbage=4, deflate=True)
        src_doc.close()
        return {"output_path": output_path, "pages_watermarked": page_count}

    @staticmethod
    def compress_pdf(input_path: str, output_path: str, image_quality: int = 75) -> Dict[str, Any]:
        """
        PDF 压缩瘦身：
        1. 深度垃圾对象回收 (Garbage Collection) 与流重编码 (Deflate)
        2. 降采样大体积图像并进行 JPEG/Deflate 再压缩
        """
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        orig_size = os.path.getsize(input_path)
        doc = pymupdf.open(input_path)
        
        # 遍历所有页面中的图像进行有损轻度降噪压缩
        for page in doc:
            for img_info in page.get_images():
                xref = img_info[0]
                try:
                    pix = pymupdf.Pixmap(doc, xref)
                    if pix.n > 4:
                        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                    # 重新以指定质量打包为 jpeg
                    compressed_bytes = pix.tobytes("jpeg", jpg_quality=image_quality)
                    doc.update_stream(xref, compressed_bytes)
                except Exception:
                    continue

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        doc.save(output_path, garbage=4, deflate=True, clean=True)
        new_size = os.path.getsize(output_path)
        doc.close()
        
        ratio = round((1 - (new_size / max(orig_size, 1))) * 100, 1)
        return {
            "output_path": output_path,
            "original_size": orig_size,
            "compressed_size": new_size,
            "reduction_percent": max(0.0, ratio)
        }

    @staticmethod
    def pdf_to_images(input_path: str, output_dir: str, dpi: int = 200, fmt: str = "png") -> List[str]:
        """PDF 各页无损导出为图片"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        os.makedirs(output_dir, exist_ok=True)
        src_doc = pymupdf.open(input_path)
        base_name = Path(input_path).stem
        image_files = []
        
        zoom = dpi / 72.0
        mat = pymupdf.Matrix(zoom, zoom)
        
        for i, page in enumerate(src_doc):
            pix = page.get_pixmap(matrix=mat, alpha=False)
            out_file = os.path.join(output_dir, f"{base_name}_p{i+1:03d}.{fmt}")
            pix.save(out_file)
            image_files.append(out_file)
            
        src_doc.close()
        return image_files

    @staticmethod
    def images_to_pdf(image_paths: List[str], output_path: str) -> Dict[str, Any]:
        """多图合并为高保真 PDF"""
        if not image_paths:
            raise ValueError("至少需要提供一张图片")
            
        doc = pymupdf.open()
        for img_path in image_paths:
            if not os.path.exists(img_path):
                continue
            img_doc = pymupdf.open(img_path)
            rect = img_doc[0].rect
            pdf_bytes = img_doc.convert_to_pdf()
            img_doc.close()
            
            img_pdf = pymupdf.open("pdf", pdf_bytes)
            page = doc.new_page(width=rect.width, height=rect.height)
            page.show_pdf_page(rect, img_pdf, 0)
            img_pdf.close()
            
        page_count = len(doc)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        doc.save(output_path, garbage=4, deflate=True)
        doc.close()
        return {"output_path": output_path, "page_count": page_count}
