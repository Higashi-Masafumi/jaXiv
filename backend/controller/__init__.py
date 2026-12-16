from fastapi import APIRouter

from .admin import router as admin_router
from .billing import router as billing_router
from .blog import router as blog_router
from .chat import router as chat_router
from .figure_suggestion import router as figure_suggestion_router
from .pdf import router as pdf_router
from .source import router as source_router
from .subscription import router as subscription_router
from .translate import router as translate_router

router = APIRouter()
router.include_router(translate_router)
router.include_router(blog_router)
router.include_router(chat_router)
router.include_router(billing_router)
router.include_router(figure_suggestion_router)
router.include_router(subscription_router)
router.include_router(admin_router)
router.include_router(pdf_router)
router.include_router(source_router)

__all__ = ['router']
