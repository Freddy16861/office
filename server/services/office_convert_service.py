"""
Office Convert Service
Word / Excel / PPT 转 PDF。依次尝试：LibreOffice（无界面）→ Microsoft Office（COM）→ WPS（COM），全部在本机完成。
"""

import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Dict, Any, List, Optional

from server.settings_store import load_settings

WORD_EXTS = {".doc", ".docx", ".rtf", ".odt", ".wps", ".txt"}
EXCEL_EXTS = {".xls", ".xlsx", ".xlsm", ".csv", ".ods", ".et"}
PPT_EXTS = {".ppt", ".pptx", ".odp", ".dps"}
OFFICE_EXTS = WORD_EXTS | EXCEL_EXTS | PPT_EXTS

# COM 应用名：(Word 类, Excel 类, PPT 类)
COM_PROGIDS = {
    "msoffice": ("Word.Application", "Excel.Application", "PowerPoint.Application"),
    "wps": ("KWps.Application", "KET.Application", "KWPP.Application"),
}

_com_lock = threading.Lock()


def _find_libreoffice(custom: str = "") -> Optional[str]:
    candidates = [custom] if custom else []
    candidates += [
        shutil.which("libreoffice") or "",
        shutil.which("soffice") or "",
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def _com_registered(progid: str) -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid))
        return True
    except OSError:
        return False


class OfficeConvertService:
    @staticmethod
    def detect_engines() -> Dict[str, Any]:
        """检测本机可用的转换引擎"""
        conf = load_settings()["converter"]
        lo = _find_libreoffice(conf.get("libreoffice_path", ""))
        try:
            import win32com.client  # noqa: F401
            has_pywin32 = True
        except ImportError:
            has_pywin32 = False
        return {
            "libreoffice": {"available": bool(lo), "path": lo},
            "msoffice": {"available": has_pywin32 and _com_registered("Word.Application")},
            "wps": {"available": has_pywin32 and _com_registered("KWps.Application")},
            "preferred": conf.get("engine", "auto"),
        }

    @classmethod
    def _engine_order(cls) -> List[str]:
        engines = cls.detect_engines()
        preferred = engines["preferred"]
        order = ["libreoffice", "msoffice", "wps"]
        if preferred in order:
            order.remove(preferred)
            order.insert(0, preferred)
        return [e for e in order if engines[e]["available"]]

    @classmethod
    def to_pdf(cls, input_path: str, output_path: str) -> Dict[str, Any]:
        ext = Path(input_path).suffix.lower()
        if ext not in OFFICE_EXTS:
            raise ValueError(f"不支持将 {ext} 转为 PDF，支持 Word / Excel / PPT / WPS 文档")
        order = cls._engine_order()
        if not order:
            raise RuntimeError("本机没有找到可用的转换引擎。请安装 LibreOffice，或安装 Microsoft Office / WPS 后重试。")

        errors = []
        for engine in order:
            try:
                if engine == "libreoffice":
                    cls._via_libreoffice(input_path, output_path)
                else:
                    cls._via_com(engine, input_path, output_path)
                if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
                    return {"output_path": output_path, "engine": engine}
                errors.append(f"{engine}: 未生成文件")
            except Exception as e:
                errors.append(f"{engine}: {e}")
        raise RuntimeError("转换失败，已尝试的引擎：" + "；".join(errors))

    @staticmethod
    def _via_libreoffice(input_path: str, output_path: str):
        soffice = _find_libreoffice(load_settings()["converter"].get("libreoffice_path", ""))
        with tempfile.TemporaryDirectory() as out_dir, tempfile.TemporaryDirectory() as profile:
            # 独立用户配置目录，避免与用户已打开的 LibreOffice 冲突
            cmd = [soffice, "--headless", "--norestore", f"-env:UserInstallation={Path(profile).resolve().as_uri()}",
                   "--convert-to", "pdf", "--outdir", out_dir, input_path]
            result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                    timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            produced = Path(out_dir) / (Path(input_path).stem + ".pdf")
            if result.returncode != 0 or not produced.exists():
                detail = (result.stderr.strip() or result.stdout.strip())[-1000:]
                raise RuntimeError(f"LibreOffice 未输出 PDF（退出码 {result.returncode}）: {detail}")
            shutil.move(str(produced), output_path)

    @staticmethod
    def _via_com(engine: str, input_path: str, output_path: str):
        import pythoncom
        import win32com.client

        src = os.path.abspath(input_path)
        dst = os.path.abspath(output_path)
        ext = Path(src).suffix.lower()
        word_id, excel_id, ppt_id = COM_PROGIDS[engine]

        # COM 必须在同一线程内初始化与使用；办公软件同一时间只处理一个转换任务
        with _com_lock:
            pythoncom.CoInitialize()
            app = None
            try:
                if ext in WORD_EXTS:
                    app = win32com.client.DispatchEx(word_id)
                    app.Visible = False
                    app.DisplayAlerts = 0
                    doc = app.Documents.Open(src, ReadOnly=True, AddToRecentFiles=False)
                    try:
                        doc.ExportAsFixedFormat(dst, 17)  # wdExportFormatPDF
                    finally:
                        doc.Close(False)
                elif ext in EXCEL_EXTS:
                    app = win32com.client.DispatchEx(excel_id)
                    app.Visible = False
                    app.DisplayAlerts = False
                    wb = app.Workbooks.Open(src, ReadOnly=True)
                    try:
                        wb.ExportAsFixedFormat(0, dst)  # xlTypePDF
                    finally:
                        wb.Close(False)
                else:
                    app = win32com.client.DispatchEx(ppt_id)
                    pres = app.Presentations.Open(src, ReadOnly=True, WithWindow=False)
                    try:
                        pres.SaveAs(dst, 32)  # ppSaveAsPDF
                    finally:
                        pres.Close()
            finally:
                if app is not None:
                    try:
                        app.Quit()
                    except Exception:
                        pass
                pythoncom.CoUninitialize()
