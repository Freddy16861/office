"""
Diff API Routes (/api/diff/*)
文档比对：对比两份 PDF / Word / Excel / PPT / 文本 的内容差异
"""

import uuid
from fastapi import APIRouter, File, UploadFile, HTTPException

from server.services.diff_service import DiffService
from server.storage.manager import StorageManager

router = APIRouter(prefix="/api/diff", tags=["Document Diff"])


@router.post("/compare")
def compare_documents(file1: UploadFile = File(...), file2: UploadFile = File(...)):
    """比对两份文档的文本内容差异（格式可以不同，例如 Word 对 PDF）"""
    path1 = StorageManager.save_upload_file(file1, "diff_input")
    path2 = StorageManager.save_upload_file(file2, "diff_input")

    out_name = StorageManager.output_name(file2.filename, "比对报告", ".html")
    out_path = StorageManager.allocate_output_path(out_name)

    try:
        res = DiffService.compare_documents(path1, path2, out_path, file1.filename, file2.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"比对失败: {str(e)}")

    return {
        "status": "success",
        "filename": out_name,
        "download_url": f"/api/download/{out_name}",
        "doc1_lines": res["doc1_lines"],
        "doc2_lines": res["doc2_lines"],
        "added": res["added"],
        "removed": res["removed"],
        "changed": res["changed"],
        "identical": res["identical"]
    }


# 旧接口保留，行为与 /compare 相同
router.add_api_route("/compare-pdfs", compare_documents, methods=["POST"], include_in_schema=False)
