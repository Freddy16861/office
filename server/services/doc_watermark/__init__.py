"""文档去水印：结构优先（直接删除水印对象），像素修补只用于扫描页。

pdf_doc.py / docx_doc.py / paper_clean.py 移植自 video-watermark-cleaner（Fremover）
提交 5cf068c，后续修复可对照同步。
"""

from .service import DocWatermarkService, WatermarkError

__all__ = ["DocWatermarkService", "WatermarkError"]
