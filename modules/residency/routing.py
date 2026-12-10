# modules/residency/routing.py
# نقطة التسجيل الوحيدة — تُستدعى من bot/handlers_registry.py.

import logging

logger = logging.getLogger(__name__)


def register_all(app) -> None:
    from modules.residency.menu import register_menu_handler
    from modules.residency.flow import register_handlers, register_result_routes

    register_menu_handler(app)
    register_handlers(app)
    register_result_routes()

    # 🪪 تقرير الإقامات (زر في «🛠️ إدارة النظام») — للأدمن وحده
    from modules.residency.report_flow import register_handlers as register_report
    register_report(app)
    logger.info("[residency] all handlers registered (نظام دورة الحياة الكامل)")
