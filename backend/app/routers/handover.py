"""礼服随车交接专用接口：语义化的封箱、取箱、回执、收回、见证、改派、发车接口。

与通用资源路由 ``/api/{module}`` 并存：前端随车交接控制台与验收脚本既可以用
这里的语义化端点，也可以走 ``/api/dress_handover/{id}/actions`` 通用动作入口。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body
from pydantic import BaseModel, Field

from app.services.handover import handover_service

router = APIRouter(prefix="/api/handover", tags=["礼服随车交接"])


class BoxIn(BaseModel):
    box_no: str | None = None
    封箱号: str | None = None
    shift: str | None = None
    班次: str | None = None
    dress_id: int | None = None
    dress_code: str | None = None
    seal_no: str | None = None
    note: str | None = None
    operator: str | None = None
    model_config = {"extra": "allow"}


class PickupIn(BaseModel):
    box_no: str | None = None
    封箱号: str | None = None
    shift: str | None = None
    班次: str | None = None
    handover_person: str | None = None
    交接人: str | None = None
    driver: str | None = None
    司机: str | None = None
    vehicle_id: int | str | None = None
    vehicle_code: str | None = None
    vehicle_model: str | None = None
    seal_intact: bool | str | None = True
    note: str | None = None
    at: str | None = None
    model_config = {"extra": "allow"}


class ReceiptIn(BaseModel):
    box_no: str | None = None
    封箱号: str | None = None
    shift: str | None = None
    班次: str | None = None
    signer: str | None = None
    签收人: str | None = None
    seal_ok: bool | str | None = True
    receipt_no: str | None = None
    submitted_at: str | None = None
    late: bool | None = False
    note: str | None = None
    model_config = {"extra": "allow"}


class ActionIn(BaseModel):
    operator: str | None = None
    witness: str | None = None
    seal_intact: bool | str | None = True
    note: str | None = None
    reason: str | None = None
    shift: str | None = None
    signer: str | None = None
    late: bool | None = False
    vehicle_id: int | str | None = None
    vehicle_code: str | None = None
    to_driver: str | None = None
    receipt: dict[str, Any] | None = None
    values: dict[str, Any] = Field(default_factory=dict)
    model_config = {"extra": "allow"}


class DepartureIn(BaseModel):
    vehicle_id: int | str | None = None
    vehicle_code: str | None = None
    driver: str | None = None
    operator: str | None = None
    note: str | None = None
    model_config = {"extra": "allow"}


def _payload(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(exclude_none=True)


@router.get("/state")
def handover_state() -> dict[str, Any]:
    """礼服试穿页与婚车页共用的交接快照：凭证、车辆、领箱记录、事件、资格核对。"""
    return handover_service.state_snapshot()


@router.get("/vouchers")
def list_vouchers(
    status: str | None = None,
    box_no: str | None = None,
    driver: str | None = None,
    vehicle_id: int | None = None,
) -> dict[str, Any]:
    state = handover_service.state_snapshot()
    items = state["vouchers"]
    if status:
        items = [v for v in items if v.get("status") == status or status in str(v.get("交接状态", ""))]
    if box_no:
        items = [v for v in items if box_no in str(v.get("封箱号", ""))]
    if driver:
        items = [v for v in items if driver in str(v.get("当前司机", ""))
                 or any(driver in str(p.get("driver", "")) for p in v.get("pickups", []))]
    if vehicle_id is not None:
        items = [v for v in items if (v.get("vehicle") or {}).get("vehicle_id") == vehicle_id
                 or (v.get("departure") or {}).get("vehicle_id") == vehicle_id]
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/vouchers/{voucher_id}")
def get_voucher(voucher_id: int) -> dict[str, Any]:
    voucher = next((v for v in handover_service.state_snapshot()["vouchers"] if v["id"] == voucher_id), None)
    if voucher is None:
        return {"ok": False, "message": f"随车交接凭证 {voucher_id} 不存在"}
    return {"ok": True, "voucher": voucher}


@router.post("/boxes")
def register_box(body: BoxIn) -> dict[str, Any]:
    return handover_service.register_box(_payload(body))


@router.post("/boxes/register")
def register_box_alias(body: BoxIn) -> dict[str, Any]:
    return handover_service.register_box(_payload(body))


@router.post("/pickups")
def create_pickup(body: PickupIn) -> dict[str, Any]:
    return handover_service.pickup(_payload(body))


@router.post("/pickup")
def create_pickup_alias(body: PickupIn) -> dict[str, Any]:
    return handover_service.pickup(_payload(body))


@router.post("/receipts")
def submit_receipt(body: ReceiptIn) -> dict[str, Any]:
    return handover_service.submit_receipt(_payload(body))


@router.post("/receipt")
def submit_receipt_alias(body: ReceiptIn) -> dict[str, Any]:
    return handover_service.submit_receipt(_payload(body))


@router.post("/vouchers/{voucher_id}/verify-receipt")
def verify_receipt(voucher_id: int, body: ActionIn | None = Body(default=None)) -> dict[str, Any]:
    return handover_service.verify_receipt(voucher_id, _payload(body) if body else {})


@router.post("/vouchers/{voucher_id}/recover")
def recover_box(voucher_id: int, body: ActionIn | None = Body(default=None)) -> dict[str, Any]:
    return handover_service.recover_box(voucher_id, _payload(body) if body else {})


@router.post("/vouchers/{voucher_id}/witness-delivery")
def witness_delivery(voucher_id: int, body: ActionIn | None = Body(default=None)) -> dict[str, Any]:
    return handover_service.witness_delivery(voucher_id, _payload(body) if body else {})


@router.post("/vouchers/{voucher_id}/reassign")
def reassign(voucher_id: int, body: ActionIn | None = Body(default=None)) -> dict[str, Any]:
    return handover_service.reassign(voucher_id, _payload(body) if body else {})


@router.post("/vehicles/{vehicle_id}/apply-departure")
def apply_departure(vehicle_id: int, body: DepartureIn | None = Body(default=None)) -> dict[str, Any]:
    payload = _payload(body) if body else {}
    payload["vehicle_id"] = vehicle_id
    return handover_service.apply_departure(vehicle_id, payload)


@router.post("/vehicles/{vehicle_id}/confirm-departure")
def confirm_departure(vehicle_id: int, body: DepartureIn | None = Body(default=None)) -> dict[str, Any]:
    payload = _payload(body) if body else {}
    payload["vehicle_id"] = vehicle_id
    return handover_service.confirm_departure(vehicle_id, payload)


@router.post("/departures/apply")
def apply_departure_by_body(body: DepartureIn) -> dict[str, Any]:
    payload = _payload(body)
    vid = payload.get("vehicle_id")
    return handover_service.apply_departure(int(vid) if isinstance(vid, int) or str(vid).isdigit() else None, payload)


@router.post("/departures/confirm")
def confirm_departure_by_body(body: DepartureIn) -> dict[str, Any]:
    payload = _payload(body)
    vid = payload.get("vehicle_id")
    return handover_service.confirm_departure(int(vid) if isinstance(vid, int) or str(vid).isdigit() else None, payload)


@router.get("/eligibility")
def eligibility() -> dict[str, Any]:
    state = handover_service.state_snapshot()
    return {"ok": True, "eligibility": state["eligibility"], "manifests": state["manifests"],
            "pickup_records": state["pickup_records"]}


@router.get("/records")
def records() -> dict[str, Any]:
    state = handover_service.state_snapshot()
    return {"ok": True, "pickup_records": state["pickup_records"], "events": state["events"],
            "manifests": state["manifests"]}


@router.post("/reset")
def reset_scenario() -> dict[str, Any]:
    return handover_service.reset_scenario()
