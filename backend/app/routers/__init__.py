"""业务路由汇总：专用随车交接接口在前，通用资源路由兜底按模块分派。"""
from __future__ import annotations

from app.routers import handover, resource

ROUTERS = [handover, resource]
