"""礼服试穿领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

随车交接能力（封箱取箱、回执核对、收回实箱、见证送达、改派）的领域逻辑在
``app.services.handover``；试穿页的交接面板直接调用 ``/api/handover``，
本服务同时把同步列（随车箱号/交接司机/交接状态）纳入列表与导出。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.handover import ACTION_ALIASES, VOUCHER_ACTIONS, handover_service


class DressFittingService(BaseModuleService):
    MODULE = "dress_fitting"
    ENTITY = "试穿记录"
    OPERATION_TERM = "确认试穿"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "礼服款式", "尺码修改", "试穿日期", "取件时间", "登记编号", "负责人",
        "生效版本", "备注说明", "随车箱号", "交接司机", "交接状态",
    ]
    REQUIRED_FIELDS = ["礼服款式", "尺码修改", "试穿日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认试穿": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 试穿记录行上也可以直接发起随车交接动作（按登记编号/关联凭证定位 7 号箱等）。
    HANDOVER_ACTIONS = {
        name for name, kind in ACTION_ALIASES.items() if kind in VOUCHER_ACTIONS
    }

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action.strip() in self.HANDOVER_ACTIONS:
            merged = dict(values or {})
            if remark:
                merged.setdefault("备注说明", remark)
            return handover_service.dress_action(entry_id, action, merged)
        return super().run_action(entry_id, action, values, remark)
