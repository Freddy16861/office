"""
Server Configuration Module
统一服务配置：路径管理、端口、缓存生命周期
"""

import os
from pathlib import Path
from contextvars import ContextVar

# 根目录定位 (d:\office)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SERVER_ROOT = PROJECT_ROOT / "server"
STORAGE_ROOT = SERVER_ROOT / "storage"
TEMP_DIR = Path(os.getenv("OFFICE_TEMP_DIR", str(STORAGE_ROOT / "temp")))
WORKSPACE = ContextVar("office_workspace", default=None)

def get_temp_dir():
    workspace = WORKSPACE.get()
    return TEMP_DIR / "workspaces" / workspace if workspace else TEMP_DIR
# 长期保存的本地设置（AI 接口、转换引擎），不随临时文件清理
DATA_DIR = Path(os.getenv("OFFICE_DATA_DIR", str(SERVER_ROOT / "data")))

# 静态资源目录：优先查找 client/dist (编译产物)，降级查找 frontend/ (早期兼容)
DIST_DIR = PROJECT_ROOT / "client" / "dist"
FRONTEND_DIR = PROJECT_ROOT / "frontend"

HOST = os.getenv("OFFICE_HOST", "127.0.0.1")
PORT = int(os.getenv("OFFICE_PORT", "4932"))

# 临时文件清理策略
TEMP_FILE_TTL_SECONDS = 7200  # 临时文件保存 2 小时后自动回收
CLEANUP_INTERVAL_SECONDS = 1800  # 后台每 30 分钟扫描一次垃圾文件

# 确保目录存在
os.makedirs(TEMP_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)
