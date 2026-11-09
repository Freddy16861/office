"""
Document Sessions
「打开一份文档 → 在阅读器里直接操作」的服务端：每个打开的文档一个会话目录，保存所有版本，
页面编辑（旋转、删除、排序、插入）生成新版本，支持撤销 / 重做；工具处理的结果也可以「替换当前文档」。
"""

import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import pymupdf

from server.config import TEMP_DIR, WORKSPACE, get_temp_dir
from server.services.office_convert_service import OFFICE_EXTS

DOCS_DIR = TEMP_DIR / "docs"

def docs_dir():
    return get_temp_dir() / "docs" if WORKSPACE.get() else DOCS_DIR
SESSION_TTL_SECONDS = 24 * 3600
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}
TEXT_EXTS = {".txt", ".md", ".csv", ".json", ".log"}
MAX_VERSIONS = 30


def _label(version: Dict[str, Any]) -> Dict[str, Any]:
    """版本的操作说明；兼容旧会话里直接存的中文文字"""
    label = version.get("label")
    if isinstance(label, dict):
        return {"key": label.get("key", ""), "vars": label.get("vars", {})}
    return {"key": "", "vars": {}, "text": label or ""}


class DocError(Exception):
    """用户能看懂的错误（400）"""


def kind_of(ext: str) -> str:
    if ext == ".pdf":
        return "pdf"
    if ext in IMAGE_EXTS:
        return "image"
    if ext in OFFICE_EXTS:
        return "office"
    if ext in TEXT_EXTS:
        return "text"
    return "other"


class DocSession:
    _locks: Dict[str, threading.Lock] = {}
    _locks_guard = threading.Lock()

    def __init__(self, doc_id: str):
        if not doc_id.isalnum():
            raise DocError("文档编号无效")
        self.id = doc_id
        self.dir = docs_dir() / doc_id
        meta_path = self.dir / "meta.json"
        if not meta_path.exists():
            raise DocError("文档已关闭或已过期，请重新打开")
        self.meta: Dict[str, Any] = json.loads(meta_path.read_text(encoding="utf-8"))
        # 每次访问都续期，打开着的文档不会被清理
        os.utime(meta_path)

    # ---------- 基础 ----------
    @classmethod
    def lock(cls, doc_id: str) -> threading.Lock:
        with cls._locks_guard:
            return cls._locks.setdefault(doc_id, threading.Lock())

    def save_meta(self):
        self.meta["touched"] = time.time()
        (self.dir / "meta.json").write_text(json.dumps(self.meta, ensure_ascii=False), encoding="utf-8")

    @property
    def ext(self) -> str:
        return self.meta["ext"]

    @property
    def kind(self) -> str:
        return self.meta["kind"]

    @property
    def current_path(self) -> Path:
        return self.dir / self.meta["versions"][self.meta["cursor"]]["file"]

    @property
    def view_pdf(self) -> Optional[Path]:
        """用来渲染页面的 PDF：PDF 本身，或 Office 文档的预览 PDF"""
        if self.kind == "pdf":
            return self.current_path
        prev = self.meta.get("preview_pdf")
        return self.dir / prev if prev else None

    @classmethod
    def create(cls, src: Path, name: str) -> "DocSession":
        doc_id = uuid.uuid4().hex[:16]
        folder = docs_dir() / doc_id
        folder.mkdir(parents=True, exist_ok=True)
        ext = Path(name).suffix.lower()
        first = f"v0{ext}"
        shutil.copyfile(src, folder / first)
        meta = {
            "id": doc_id, "name": Path(name).name, "ext": ext, "kind": kind_of(ext),
            "versions": [{"file": first, "label": {"key": "open"}, "time": time.time()}], "cursor": 0,
            "created": time.time(),
        }
        (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        s = cls(doc_id)
        if s.kind == "office":
            s._make_office_preview()
        return s

    def _make_office_preview(self):
        from server.services.office_convert_service import OfficeConvertService
        target = self.dir / f"preview_{self.meta['cursor']}.pdf"
        try:
            OfficeConvertService.to_pdf(str(self.current_path), str(target))
            self.meta["preview_pdf"] = target.name
            self.meta.pop("preview_error", None)
        except Exception as e:
            self.meta["preview_pdf"] = None
            self.meta["preview_error"] = str(e)[:300]
        self.save_meta()

    # ---------- 信息 ----------
    def info(self) -> Dict[str, Any]:
        path = self.current_path
        info: Dict[str, Any] = {
            "id": self.id, "name": self.meta["name"], "ext": self.ext, "kind": self.kind,
            "size": path.stat().st_size, "version": self.meta["cursor"],
            # 每个版本文件唯一的标识：撤销后再修改时版本序号会重复，页面图片缓存要用它区分
            "rev": Path(self.meta["versions"][self.meta["cursor"]]["file"]).stem,
            # 操作说明是 {"key", "vars"}，由前端按界面语言翻译
            "version_label": _label(self.meta["versions"][self.meta["cursor"]]),
            "can_undo": self.meta["cursor"] > 0,
            "can_redo": self.meta["cursor"] < len(self.meta["versions"]) - 1,
            "modified": self.meta["cursor"] > 0,
            "undo_label": _label(self.meta["versions"][self.meta["cursor"]]) if self.meta["cursor"] > 0 else None,
            "redo_label": (_label(self.meta["versions"][self.meta["cursor"] + 1])
                           if self.meta["cursor"] < len(self.meta["versions"]) - 1 else None),
            "pages": [], "page_count": 0, "encrypted": False, "scanned": False, "scanned_pages": 0,
            "editable_pages": False,
        }
        if self.kind == "office":
            info["preview_error"] = self.meta.get("preview_error")
        if self.kind == "image":
            from PIL import Image
            with Image.open(path) as im:
                info["pages"] = [{"w": im.width, "h": im.height}]
                info["page_count"] = 1
            return info
        view = self.view_pdf
        if view and view.exists():
            with pymupdf.open(view) as doc:
                if doc.needs_pass:
                    info["encrypted"] = True
                    return info
                info["page_count"] = len(doc)
                info["pages"] = [{"w": round(p.rect.width, 1), "h": round(p.rect.height, 1)} for p in doc]
                if self.kind == "pdf":
                    info["editable_pages"] = True
                    from server.services.ocr_service import OCRService
                    # 只看前 200 页，超长文档避免每次刷新都很慢
                    flags = [OCRService.page_needs_ocr(doc[i]) for i in range(min(len(doc), 200))]
                    info["scanned_pages"] = sum(flags)
                    info["scanned"] = info["scanned_pages"] > 0
        return info

    # ---------- 版本 ----------
    def new_version_path(self) -> Path:
        n = len(list(self.dir.glob("v*"))) + 1
        while (self.dir / f"v{n}{self.ext}").exists():
            n += 1
        return self.dir / f"v{n}{self.ext}"

    def commit(self, new_file: Path, label: Dict[str, Any]):
        """把 new_file 作为新版本，丢弃当前之后的重做记录"""
        versions = self.meta["versions"][: self.meta["cursor"] + 1]
        versions.append({"file": new_file.name, "label": label, "time": time.time()})
        # 版本太多时丢掉最早的中间版本（保留原始文件）
        while len(versions) > MAX_VERSIONS:
            dropped = versions.pop(1)
            (self.dir / dropped["file"]).unlink(missing_ok=True)
        self.meta["versions"] = versions
        self.meta["cursor"] = len(versions) - 1
        self.save_meta()
        if self.kind == "office":
            self._make_office_preview()

    def undo(self):
        if self.meta["cursor"] == 0:
            raise DocError("没有可以撤销的操作")
        self.meta["cursor"] -= 1
        self.save_meta()
        if self.kind == "office":
            self._make_office_preview()

    def redo(self):
        if self.meta["cursor"] >= len(self.meta["versions"]) - 1:
            raise DocError("没有可以重做的操作")
        self.meta["cursor"] += 1
        self.save_meta()
        if self.kind == "office":
            self._make_office_preview()

    def replace_with(self, src: Path, label: Dict[str, Any]):
        if src.suffix.lower() != self.ext:
            raise DocError(f"结果是 {src.suffix} 文件，不能替换当前的 {self.ext} 文档，请作为新文档打开")
        dst = self.new_version_path()
        shutil.copyfile(src, dst)
        self.commit(dst, label)

    # ---------- 页面渲染 ----------
    def render_page(self, index: int, width: int) -> bytes:
        width = max(80, min(int(width), 2400))
        if self.kind == "image":
            from PIL import Image
            import io
            with Image.open(self.current_path) as im:
                im = im.convert("RGB")
                if im.width > width:
                    im = im.resize((width, round(im.height * width / im.width)))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=88)
                return buf.getvalue()
        view = self.view_pdf
        if not view or not view.exists():
            raise DocError("这个文档没有可显示的页面")
        with pymupdf.open(view) as doc:
            if doc.needs_pass:
                raise DocError("文档有打开密码，请先输入密码")
            if not 0 <= index < len(doc):
                raise DocError("页码超出范围")
            page = doc[index]
            zoom = width / page.rect.width
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            return pix.tobytes("jpeg", jpg_quality=88)

    # ---------- 页面编辑 ----------
    def edit_pages(self, op: str, pages: List[int], angle: int = 90, order: Optional[List[int]] = None,
                   insert_path: Optional[Path] = None, at: Optional[int] = None) -> str:
        """pages / order / at 都从 1 开始；返回操作说明"""
        if self.kind == "image":
            return self._edit_image(op, angle)
        if self.kind != "pdf":
            raise DocError("只有 PDF 和图片可以直接编辑页面；Office 文档请先「转为 PDF」")
        out = self.new_version_path()
        with pymupdf.open(self.current_path) as doc:
            if doc.needs_pass:
                raise DocError("文档有打开密码，请先输入密码")
            n = len(doc)
            idx = sorted({p - 1 for p in pages if 1 <= p <= n})
            if op == "rotate":
                targets = idx or list(range(n))
                for i in targets:
                    doc[i].set_rotation((doc[i].rotation + angle) % 360)
                label = {"key": "rotate", "vars": {"n": len(targets)}} if idx else {"key": "rotateAll"}
            elif op == "delete":
                if not idx:
                    raise DocError("请先选中要删除的页面")
                if len(idx) >= n:
                    raise DocError("不能删除全部页面")
                doc.delete_pages(idx)
                label = {"key": "delete", "vars": {"n": len(idx)}}
            elif op == "move":
                if not order or sorted(order) != list(range(1, n + 1)):
                    raise DocError("页面顺序无效")
                doc.select([p - 1 for p in order])
                label = {"key": "move"}
            elif op == "duplicate":
                if not idx:
                    raise DocError("请先选中要复制的页面")
                for offset, i in enumerate(idx):
                    doc.fullcopy_page(i + offset, i + offset + 1)
                label = {"key": "duplicate", "vars": {"n": len(idx)}}
            elif op == "insert-blank":
                pos = min(max(at or n, 0), n)
                ref = doc[max(pos - 1, 0)].rect
                doc.new_page(pno=pos, width=ref.width, height=ref.height)
                label = {"key": "insertBlank"}
            elif op == "insert":
                if not insert_path:
                    raise DocError("请选择要插入的文件")
                pos = min(max(at if at is not None else n, 0), n)
                ext = insert_path.suffix.lower()
                if ext == ".pdf":
                    src = pymupdf.open(insert_path)
                elif ext in IMAGE_EXTS:
                    img = pymupdf.open(insert_path)
                    src = pymupdf.open("pdf", img.convert_to_pdf())
                    img.close()
                else:
                    raise DocError("只能插入 PDF 或图片")
                with src:
                    if src.needs_pass:
                        raise DocError("要插入的 PDF 有打开密码")
                    count = len(src)
                    doc.insert_pdf(src, start_at=pos)
                label = {"key": "insert", "vars": {"n": count}}
            else:
                raise DocError("不支持的页面操作")
            doc.save(out, garbage=3, deflate=True)
        self.commit(out, label)
        return label

    def _edit_image(self, op: str, angle: int) -> str:
        if op != "rotate":
            raise DocError("图片只支持旋转；需要多页请「转为 PDF」")
        from PIL import Image, ImageOps
        out = self.new_version_path()
        with Image.open(self.current_path) as im:
            im = ImageOps.exif_transpose(im)
            # PIL 的 rotate 是逆时针
            rotated = im.rotate(-angle, expand=True)
            fmt = {".jpg": "JPEG", ".jpeg": "JPEG"}.get(self.ext)
            if fmt == "JPEG" and rotated.mode not in ("RGB", "L"):
                rotated = rotated.convert("RGB")
            rotated.save(out, fmt, quality=95) if fmt else rotated.save(out)
        label = {"key": "rotateImage"}
        self.commit(out, label)
        return label

    def extract_pages(self, pages: List[int], out_path: Path) -> int:
        with pymupdf.open(self.current_path) as doc:
            idx = sorted({p - 1 for p in pages if 1 <= p <= len(doc)})
            if not idx:
                raise DocError("请先选中要提取的页面")
            doc.select(idx)
            doc.save(out_path, garbage=3, deflate=True)
        return len(idx)

    def unlock(self, password: str):
        out = self.new_version_path()
        with pymupdf.open(self.current_path) as doc:
            if not doc.needs_pass:
                raise DocError("这个文档没有打开密码")
            if not doc.authenticate(password):
                raise DocError("密码不正确")
            doc.save(out, encryption=pymupdf.PDF_ENCRYPT_NONE, garbage=3, deflate=True)
        self.commit(out, {"key": "unlock"})

    # ---------- 文字 ----------
    def page_texts(self, ocr: bool = False) -> Dict[str, Any]:
        from server.services.ocr_service import OCRService
        if self.kind == "image":
            res = OCRService.recognize_image(str(self.current_path))
            return {"pages": [{"page": 1, "text": res["full_text"], "ocr": True}], "engine": OCRService.engine_name()}
        if self.kind == "pdf" or (self.kind == "office" and self.view_pdf):
            out = []
            with pymupdf.open(self.view_pdf) as doc:
                for i, page in enumerate(doc):
                    if OCRService.page_needs_ocr(page):
                        if ocr:
                            out.append({"page": i + 1, "text": OCRService.recognize_page(page)["full_text"], "ocr": True})
                        else:
                            out.append({"page": i + 1, "text": "", "ocr": False, "scanned": True})
                    else:
                        out.append({"page": i + 1, "text": page.get_text().strip(), "ocr": False})
            return {"pages": out, "engine": OCRService.engine_name() if ocr else ""}
        from server.services.text_extract import extract_text
        return {"pages": [{"page": 1, "text": extract_text(str(self.current_path)), "ocr": False}], "engine": ""}

    def make_searchable(self) -> Dict[str, Any]:
        from server.services.ocr_service import OCRService
        if self.kind != "pdf":
            raise DocError("只有 PDF 可以生成可搜索文字层")
        out = self.new_version_path()
        res = OCRService.make_searchable_pdf(str(self.current_path), str(out))
        if not res["pages_recognized"]:
            out.unlink(missing_ok=True)
            raise DocError("每一页都已经有文字层，不需要识别")
        self.commit(out, {"key": "ocr"})
        return res


def clean_expired_sessions(roots=None):
    now = time.time()
    for folder in (folder for root in (roots or [docs_dir()]) if root.exists() for folder in root.iterdir()):
        meta = folder / "meta.json"
        try:
            age = now - (meta.stat().st_mtime if meta.exists() else folder.stat().st_mtime)
            if age > SESSION_TTL_SECONDS:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass
