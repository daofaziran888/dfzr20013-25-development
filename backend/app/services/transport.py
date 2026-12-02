"""婚车调度领域服务：车辆安排的字段、状态和动作来自业务配置。

发车动作（申请发车 / 离场核对确认发车）不再只改车辆状态，而是委托
``DressHandoverService`` 凭礼服随车交接凭证核对实际箱号与司机后放行，
并把随车箱号/交接司机/交接状态同步回本模块记录。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.handover import ACTION_ALIASES, handover_service


class TransportService(BaseModuleService):
    MODULE = "transport"
    ENTITY = "车辆安排"
    OPERATION_TERM = "排车确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "车辆型号", "司机安排", "接送路线", "到达时间", "登记编号", "负责人",
        "生效版本", "备注说明", "随车箱号", "交接司机", "交接状态",
    ]
    REQUIRED_FIELDS = ["车辆型号", "司机安排", "接送路线"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"排车确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 婚车页面上的发车动作走随车交接凭证闸门；其余动作沿用通用状态流转。
    HANDOVER_DEPARTURE_ACTIONS = {
        "申请发车", "司机申请发车", "确认发车", "离场核对", "核对发车", "放行发车",
    }

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action.strip() in self.HANDOVER_DEPARTURE_ACTIONS or ACTION_ALIASES.get(action.strip()) in {
            "apply_departure", "confirm_departure",
        }:
            merged = dict(values or {})
            if remark:
                merged.setdefault("note", remark)
            return handover_service.vehicle_action(entry_id, action, merged)
        return super().run_action(entry_id, action, values, remark)
