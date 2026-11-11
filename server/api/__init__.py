from .pdf_routes import router as pdf_router
from .convert_routes import router as convert_router
from .ocr_routes import router as ocr_router
from .diff_routes import router as diff_router
from .ai_routes import router as ai_router
from .system_routes import router as system_router
from .doc_routes import router as doc_router
from .daily_routes import router as daily_router

__all__ = [
    "pdf_router",
    "convert_router",
    "ocr_router",
    "diff_router",
    "ai_router",
    "system_router",
    "doc_router",
    "daily_router"
]
