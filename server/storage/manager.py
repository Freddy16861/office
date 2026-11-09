"""
Storage & Temp File Lifecycle Manager
受控临时存储管理器：负责安全文件保存、隔离会话目录以及定时垃圾回收 (TTL Cleaner)
"""

import os
import re
import time
import shutil
import uuid
import threading
from typing import List
from pathlib import Path
from fastapi import UploadFile

from server.config import get_temp_dir, TEMP_DIR, TEMP_FILE_TTL_SECONDS, CLEANUP_INTERVAL_SECONDS


class StorageManager:
    _cleaner_started = False
    _lock = threading.Lock()

    @classmethod
    def get_temp_dir(cls) -> Path:
        os.makedirs(get_temp_dir(), exist_ok=True)
        return get_temp_dir()

    @classmethod
    def save_upload_file(cls, upload_file: UploadFile, subfolder: str = "uploads") -> str:
        """安全保存上传的文件至隔离目录"""
        folder = get_temp_dir() / subfolder
        os.makedirs(folder, exist_ok=True)
        
        # 安全规避特殊字符
        filename = Path(upload_file.filename).name if upload_file.filename else "upload.bin"
        unique_name = f"{uuid.uuid4().hex[:12]}_{filename}"
        file_path = folder / unique_name

        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(upload_file.file, buffer)
            
        return str(file_path)

    @classmethod
    def allocate_output_path(cls, filename: str, subfolder: str = "outputs") -> str:
        """分配一个输出文件路径"""
        folder = get_temp_dir() / subfolder
        os.makedirs(folder, exist_ok=True)
        return str(folder / filename)

    @staticmethod
    def output_name(source_filename: str, label: str, ext: str) -> str:
        """成果文件名：原文件名 + 操作说明 + 4 位随机码（避免同名覆盖），如「合同_压缩_3f2a.pdf」"""
        stem = Path(source_filename or "文件").stem[:60] or "文件"
        stem = re.sub(r'[\/:*?"<>|]+', "_", stem)
        ext = ext if ext.startswith(".") else f".{ext}"
        return f"{stem}{'_' + label if label else ''}_{uuid.uuid4().hex[:4]}{ext}"

    @classmethod
    def find_file(cls, filename: str) -> Path | None:
        """在 temp 目录及子目录递归查找文件"""
        target_name = Path(filename).name
        docs_dir = get_temp_dir() / "docs"
        for p in get_temp_dir().rglob(target_name):
            if p.is_file() and docs_dir not in p.parents:
                return p
        return None

    @classmethod
    def clean_expired_files(cls):
        """扫描并清理超过 TTL 的孤立临时文件"""
        now = time.time()
        removed_count = 0
        docs_roots = [TEMP_DIR / "docs"] + list((TEMP_DIR / "workspaces").glob("*/docs"))
        try:
            from server.services.doc_session import clean_expired_sessions
            clean_expired_sessions(docs_roots)
        except Exception as e:
            print(f"[StorageCleaner] Doc session clean error: {e}")
        try:
            for item in TEMP_DIR.rglob("*"):
                # 打开中的文档由文档会话自己按最后访问时间清理
                if any(item == docs_dir or docs_dir in item.parents for docs_dir in docs_roots):
                    continue
                if item.is_file():
                    file_age = now - item.stat().st_mtime
                    if file_age > TEMP_FILE_TTL_SECONDS:
                        try:
                            item.unlink()
                            removed_count += 1
                        except Exception:
                            pass
                elif item.is_dir() and item != TEMP_DIR:
                    # 如果空目录则清理
                    try:
                        if not any(item.iterdir()):
                            item.rmdir()
                    except Exception:
                        pass
        except Exception as e:
            print(f"[StorageCleaner] Clean error: {e}")

        if removed_count > 0:
            print(f"[StorageCleaner] Recycled {removed_count} expired temp files.")

    @classmethod
    def start_background_cleaner(cls):
        """启动后台定时清理守护线程"""
        with cls._lock:
            if cls._cleaner_started:
                return
            cls._cleaner_started = True

            def worker():
                while True:
                    time.sleep(CLEANUP_INTERVAL_SECONDS)
                    cls.clean_expired_files()

            t = threading.Thread(target=worker, daemon=True, name="StorageCleanerThread")
            t.start()
            print(f"[StorageCleaner] Background worker started (TTL={TEMP_FILE_TTL_SECONDS}s, Interval={CLEANUP_INTERVAL_SECONDS}s)")
