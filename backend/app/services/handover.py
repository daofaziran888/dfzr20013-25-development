"""礼服随车交接领域服务。

把礼服试穿的出库封箱件（封箱号 + 班次 + 交接人）与婚车调度的车辆/司机
用「礼服随车交接凭证」串起来，覆盖：

- 封箱出库登记（未取件的箱子）；
- 现场取箱交接（必须提供班次、封箱号、交接人，并指定有效运输人）；
- 封签回执的提交/恢复与班次、封箱号、签收人核对（另一班次回执不能确认 7 号箱）；
- 现场核实封签后从司机手中收回实箱，或见证司机持有效签收直接送达；
- 改派登记（只记录改派诉求，不改变当前实际保管人；已发车历史凭证冻结）；
- 司机分别申请发车、调度凭凭证做离场核对并冻结发车封箱清单；
- 把箱号/司机/状态同步回 dress_fitting 与 transport 两个模块的记录，
  保证礼服试穿页与婚车页刷新后看到同一份实际载运数据。

所有业务校验失败都返回 ``{"ok": False, "message": ...}``（HTTP 200），
与通用资源动作接口的约定一致。
"""
from __future__ import annotations

import copy
import re
from datetime import datetime
from typing import Any

from app.seed import SEED_ROWS
from app.store import store
from app.services.base import BaseModuleService


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


_BOX_DIGITS = re.compile(r"(\d+)")


def box_key(value: Any) -> str:
    """把 ``7`` / ``7号箱`` / ``BOX-07`` 归一成数字键 ``"7"``。"""
    if value is None:
        return ""
    text = str(value).strip()
    match = _BOX_DIGITS.search(text)
    return match.group(1) if match else text.casefold()


def box_label(value: Any) -> str:
    """归一展示用封箱号：数字箱号统一成 ``7号箱``。"""
    key = box_key(value)
    if not key:
        return ""
    if key.isdigit():
        return f"{int(key)}号箱"
    return str(value).strip()


def clean_text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


# 凭证生命周期状态（同时作为通用列表的 status 取值）。
STATUS_PENDING = "待交接"      # 已封箱出库，尚未现场取件（未取件）
STATUS_TRANSIT = "运输中"      # 已办理现场取箱，箱子在有效运输人/车上
STATUS_DEPARTED = "已发车"     # 离场核对通过，发车清单已冻结
STATUS_DELIVERED = "已签收"   # 凭有效封签回执完成签收送达
STATUS_RECOVERED = "已收回"    # 试穿员现场从司机手中收回实箱，待重新安排

TERMINAL_STATUSES = {STATUS_DEPARTED, STATUS_DELIVERED}

# 动作别名 -> 内部处理名，方便通用动作接口与不同调用方使用同一套语义。
ACTION_ALIASES = {
    "封箱出库": "register",
    "登记封箱": "register",
    "现场取箱": "pickup",
    "办理取箱": "pickup",
    "取箱交接": "pickup",
    "重新交接": "pickup",
    "重新安排交接": "pickup",
    "收回实箱": "recover",
    "现场收回": "recover",
    "从司机手中收回": "recover",
    "见证送达": "witness",
    "见证签收": "witness",
    "见证有效签收送达": "witness",
    "提交回执": "receipt",
    "补录回执": "receipt",
    "恢复回执": "receipt",
    "恢复封签回执": "receipt",
    "回执到达": "receipt",
    "核对回执": "verify_receipt",
    "核验回执": "verify_receipt",
    "核对封签回执": "verify_receipt",
    "确认签收": "verify_receipt",
    "改派": "reassign",
    "登记改派": "reassign",
    "发起改派": "reassign",
    "申请发车": "apply_departure",
    "司机申请发车": "apply_departure",
    "确认发车": "confirm_departure",
    "离场核对": "confirm_departure",
    "核对发车": "confirm_departure",
    "放行发车": "confirm_departure",
}

VOUCHER_ACTIONS = {
    "register", "pickup", "recover", "witness", "receipt",
    "verify_receipt", "reassign",
}
VEHICLE_ACTIONS = {"apply_departure", "confirm_departure"}


class DressHandoverService(BaseModuleService):
    MODULE = "dress_handover"
    ENTITY = "随车交接凭证"
    LIST_FIELDS = [
        "凭证编号", "封箱号", "班次", "交接人", "当前司机", "当前车辆",
        "交接状态", "封签状态", "回执状态", "发车状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["封箱号"]
    STATUS_ORDER = [
        STATUS_PENDING, STATUS_TRANSIT, STATUS_DEPARTED,
        STATUS_DELIVERED, STATUS_RECOVERED,
    ]
    ACTION_RULES: dict[str, str] = {}

    # ------------------------------------------------------------------
    # 通用模块骨架：dress_handover 也走统一资源路由
    # ------------------------------------------------------------------
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is not None and not missing:
            self.sync_pages()
        return entry, missing

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [f for f in self.REQUIRED_FIELDS if not clean_text(values.get(f))]
        if missing:
            return None, missing
        result = self._register_box(store.rows(self.MODULE), values)
        return result.get("voucher"), [] if result.get("ok") else [f"封箱号"]

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """通用动作入口：在一个 handover 写事务内分派，提交后同步两个页面。"""
        payload = dict(values or {})
        if remark and not payload.get("备注"):
            payload["备注"] = remark
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            voucher = self._find_voucher(rows, vid=entry_id)
            if voucher is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"
            kind = ACTION_ALIASES.get(action.strip())
            if kind is None:
                return None, f"动作「{action}」不属于随车交接可执行范围"
            result = self._dispatch_voucher_action(rows, voucher, kind, payload)
        # 通用动作接口以 entry 是否为空判定 ActionResult.ok；业务校验失败时
        # 事务内的审计留痕（如被驳回的回执）已提交，但必须回 None 让调用方看到 ok=false。
        if not result.get("ok"):
            return None, result.get("message", "交接操作未通过核对")
        self.sync_pages()
        return result.get("voucher"), result.get("message", "操作完成")

    def _dispatch_voucher_action(
        self, rows: list[dict[str, Any]], voucher: dict[str, Any],
        kind: str, payload: dict[str, Any],
    ) -> dict[str, Any]:
        vid = voucher["id"]
        if kind == "register":
            return self._register_box(rows, {**payload, "封箱号": payload.get("封箱号") or voucher.get("封箱号")})
        if kind == "pickup":
            return self._pickup(rows, {**payload, "封箱号": payload.get("封箱号") or voucher.get("封箱号")})
        if kind == "recover":
            return self._recover(rows, vid, payload)
        if kind == "witness":
            return self._witness_delivery(rows, vid, payload)
        if kind == "receipt":
            return self._submit_receipt(rows, {**payload, "封箱号": payload.get("封箱号") or voucher.get("封箱号")})
        if kind == "verify_receipt":
            return self._verify_receipt(rows, vid, payload)
        if kind == "reassign":
            return self._reassign(rows, vid, payload)
        if kind == "apply_departure":
            vehicle_id = (voucher.get("vehicle") or {}).get("vehicle_id")
            return self._apply_departure_locked(rows, int(vehicle_id) if vehicle_id else None, payload)
        if kind == "confirm_departure":
            vehicle_id = (voucher.get("vehicle") or {}).get("vehicle_id")
            return self._confirm_departure_locked(rows, int(vehicle_id) if vehicle_id else None, payload)
        return {"ok": False, "message": f"不支持的交接动作：{kind}"}

    # ------------------------------------------------------------------
    # 对外语义化方法（专用路由调用；各自管理事务与页面同步）
    # ------------------------------------------------------------------
    def register_box(self, payload: dict[str, Any]) -> dict[str, Any]:
        with store.edit(self.MODULE):
            result = self._register_box(store.rows(self.MODULE), payload)
        if result.get("ok"):
            self.sync_pages()
        return result

    def pickup(self, payload: dict[str, Any]) -> dict[str, Any]:
        with store.edit(self.MODULE):
            result = self._pickup(store.rows(self.MODULE), payload)
        if result.get("ok"):
            self.sync_pages()
        return result

    def submit_receipt(self, payload: dict[str, Any]) -> dict[str, Any]:
        with store.edit(self.MODULE):
            result = self._submit_receipt(store.rows(self.MODULE), payload)
        if result.get("ok"):
            self.sync_pages()
        return result

    def verify_receipt(self, voucher_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            result = self._verify_receipt(store.rows(self.MODULE), voucher_id, payload or {})
        if result.get("ok"):
            self.sync_pages()
        return result

    def recover_box(self, voucher_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            result = self._recover(store.rows(self.MODULE), voucher_id, payload or {})
        if result.get("ok"):
            self.sync_pages()
        return result

    def witness_delivery(self, voucher_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            result = self._witness_delivery(store.rows(self.MODULE), voucher_id, payload or {})
        if result.get("ok"):
            self.sync_pages()
        return result

    def reassign(self, voucher_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            result = self._reassign(store.rows(self.MODULE), voucher_id, payload or {})
        if result.get("ok"):
            self.sync_pages()
        return result

    def apply_departure(self, vehicle_id: int | None, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            vehicle = self._resolve_vehicle(vehicle_id, payload)
            if vehicle is None:
                return {"ok": False, "message": "未找到对应的婚车安排（车辆），无法申请发车"}
            result = self._apply_departure_locked(rows, int(vehicle["id"]), payload)
        if result.get("ok"):
            self.sync_pages()
        return result

    def confirm_departure(self, vehicle_id: int | None, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            vehicle = self._resolve_vehicle(vehicle_id, payload)
            if vehicle is None:
                return {"ok": False, "message": "未找到对应的婚车安排（车辆），无法核对发车"}
            result = self._confirm_departure_locked(rows, int(vehicle["id"]), payload)
        if result.get("ok"):
            self.sync_pages()
        return result

    def vehicle_action(self, vehicle_id: int, action: str, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """供 transport 模块通用动作入口委托：申请/确认发车。"""
        kind = ACTION_ALIASES.get(action.strip())
        if kind == "apply_departure":
            result = self.apply_departure(vehicle_id, values)
        elif kind == "confirm_departure":
            result = self.confirm_departure(vehicle_id, values)
        else:
            result = {"ok": False, "message": f"动作「{action}」不属于婚车随车交接发车动作"}
        if not result.get("ok"):
            return None, result.get("message", "发车核对未通过")
        # 通用 transport 动作接口约定回传被操作的车辆安排记录（同步列已写回）。
        return store.find("transport", vehicle_id), result.get("message", "")

    def dress_action(self, dress_id: int, action: str, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """供 dress_fitting 模块通用动作入口委托：按试穿记录找到关联凭证再执行。"""
        kind = ACTION_ALIASES.get(action.strip())
        if kind not in VOUCHER_ACTIONS:
            return None, f"动作「{action}」不属于礼服随车交接范围"
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            voucher = self._find_voucher(rows, box_no=values.get("封箱号"))
            if voucher is None:
                dress = store.find("dress_fitting", dress_id)
                code = (dress or {}).get("登记编号")
                voucher = next(
                    (v for v in rows
                     if (v.get("dress") or {}).get("dress_id") == dress_id
                     or (code and (v.get("dress") or {}).get("登记编号") == code)),
                    None,
                )
            if voucher is None:
                return None, "该试穿记录还没有礼服随车交接凭证，请先办理封箱出库"
            payload = dict(values)
            payload.setdefault("封箱号", voucher.get("封箱号"))
            result = self._dispatch_voucher_action(rows, voucher, kind, payload)
        if not result.get("ok"):
            return None, result.get("message", "交接操作未通过核对")
        self.sync_pages()
        return result.get("voucher"), result.get("message", "操作完成")

    def reset_scenario(self) -> dict[str, Any]:
        """恢复内置演练场景（7 号箱 + 司机甲 + 两辆装货区婚车），供演练/验收重放。"""
        scenario = copy.deepcopy(SEED_ROWS[self.MODULE])
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            rows.clear()
            rows.extend(scenario)
        self._upsert_module_rows("dress_fitting", [
            row for row in SEED_ROWS["dress_fitting"] if row.get("id") == 4
        ])
        self._upsert_module_rows("transport", [
            row for row in SEED_ROWS["transport"] if row.get("id") in (4, 5)
        ])
        self.sync_pages()
        return {"ok": True, "message": "随车交接演练场景已恢复：7号箱在司机甲车上，TRAN-0004/TRAN-0005 两车在装货区待发",
                "state": self.state_snapshot()}

    # ------------------------------------------------------------------
    # 状态快照：礼服页与婚车页共用同一份读取结果
    # ------------------------------------------------------------------
    def state_snapshot(self) -> dict[str, Any]:
        vouchers = list(store.rows(self.MODULE))
        vehicles = list(store.rows("transport"))
        dresses = list(store.rows("dress_fitting"))
        pickup_records: list[dict[str, Any]] = []
        events: list[dict[str, Any]] = []
        manifests: list[dict[str, Any]] = []
        seen_manifests: set[str] = set()
        for v in vouchers:
            for p in v.get("pickups", []):
                pickup_records.append({
                    "voucher_id": v["id"],
                    "凭证编号": v.get("凭证编号"),
                    **p,
                })
            for e in v.get("events", []):
                events.append({"voucher_id": v["id"], "封箱号": v.get("封箱号"), **e})
            manifest = v.get("departure")
            if manifest and manifest.get("manifest_no") not in seen_manifests:
                seen_manifests.add(manifest["manifest_no"])
                manifests.append(manifest)
        events.sort(key=lambda e: str(e.get("at", "")))
        pickup_records.sort(key=lambda p: str(p.get("at", "")))
        eligibility = [self._vehicle_eligibility(veh, vouchers) for veh in vehicles]
        return {
            "ok": True,
            "shifts": ["早班", "中班", "晚班"],
            "vouchers": vouchers,
            "vehicles": vehicles,
            "dresses": dresses,
            "pickup_records": pickup_records,
            "events": events,
            "manifests": manifests,
            "eligibility": eligibility,
        }

    # ------------------------------------------------------------------
    # 纯领域处理：以下方法都在 handover 写事务内运行，直接改 rows 中的凭证
    # ------------------------------------------------------------------
    @staticmethod
    def _find_voucher(
        rows: list[dict[str, Any]], *, vid: int | None = None, box_no: Any = None,
    ) -> dict[str, Any] | None:
        if vid is not None:
            return next((r for r in rows if r.get("id") == vid), None)
        if box_no is None or clean_text(box_no) == "":
            return None
        key = box_key(box_no)
        for row in rows:
            if box_key(row.get("封箱号")) == key:
                return row
        return None

    @staticmethod
    def _add_event(voucher: dict[str, Any], action: str, actor: str, detail: str) -> None:
        voucher.setdefault("events", []).append({
            "at": now_str(), "action": action,
            "actor": actor or "试穿员", "detail": detail,
        })
        voucher["updated_at"] = now_str()

    @staticmethod
    def _as_int(value: Any) -> int | None:
        if isinstance(value, int):
            return value
        text = clean_text(value)
        return int(text) if text.isdigit() else None

    def _resolve_vehicle(self, vehicle_id: int | None, payload: dict[str, Any]) -> dict[str, Any] | None:
        vid = self._as_int(vehicle_id)
        if vid is not None:
            return store.find("transport", vid)
        code = clean_text(payload.get("vehicle_code") or payload.get("车辆登记编号") or payload.get("登记编号"))
        if code:
            return next((r for r in store.rows("transport") if str(r.get("登记编号", "")).strip() == code), None)
        driver = clean_text(payload.get("driver") or payload.get("司机"))
        if driver:
            return next(
                (r for r in store.rows("transport")
                 if driver == clean_text(r.get("司机安排")) or driver in str(r.get("司机安排", ""))),
                None,
            )
        return None

    @staticmethod
    def _vehicle_on_voucher(voucher: dict[str, Any], vehicle: dict[str, Any]) -> bool:
        snap = voucher.get("vehicle") or {}
        if snap.get("vehicle_id") is not None and int(snap["vehicle_id"]) == int(vehicle["id"]):
            return True
        code = clean_text(vehicle.get("登记编号"))
        if code and clean_text(snap.get("登记编号")) == code:
            return True
        driver = clean_text(vehicle.get("司机安排"))
        if driver and clean_text(voucher.get("当前司机")) == driver:
            return True
        for pickup in voucher.get("pickups", []):
            if pickup.get("state") == "有效领箱" and clean_text(pickup.get("driver")) == driver:
                return True
        return False

    @staticmethod
    def _vehicle_ever_on_voucher(voucher: dict[str, Any], vehicle: dict[str, Any]) -> bool:
        """历史关联：当前交接关系、任一领箱记录（含已收回）或发车清单指向该车。"""
        if DressHandoverService._vehicle_on_voucher(voucher, vehicle):
            return True
        rid = int(vehicle.get("id", 0))
        code = clean_text(vehicle.get("登记编号"))
        driver = clean_text(vehicle.get("司机安排"))
        for pickup in voucher.get("pickups", []):
            if pickup.get("vehicle_id") is not None and int(pickup.get("vehicle_id")) == rid:
                return True
            if code and clean_text(pickup.get("登记编号")) == code:
                return True
            if driver and clean_text(pickup.get("driver")) == driver:
                return True
        departure = voucher.get("departure") or {}
        if departure.get("vehicle_id") is not None and int(departure["vehicle_id"]) == rid:
            return True
        return False

    def _vehicle_eligibility(self, vehicle: dict[str, Any], vouchers: list[dict[str, Any]]) -> dict[str, Any]:
        active_boxes: list[str] = []
        departed_boxes: list[str] = []
        manifest = None
        application = None
        for v in vouchers:
            if not self._vehicle_on_voucher(v, vehicle):
                continue
            if v.get("departure") and int(v["departure"].get("vehicle_id", -1)) == int(vehicle["id"]):
                departed_boxes.append(v.get("封箱号", ""))
                manifest = v["departure"]
            elif v.get("status") == STATUS_TRANSIT:
                active_boxes.append(v.get("封箱号", ""))
            if v.get("departure_application") and (v.get("departure_application") or {}).get("vehicle_id") == vehicle["id"]:
                application = v["departure_application"]
        return {
            "vehicle_id": vehicle["id"],
            "vehicle_code": vehicle.get("登记编号", ""),
            "vehicle_model": vehicle.get("车辆型号", ""),
            "driver": vehicle.get("司机安排", ""),
            "eligible": bool(active_boxes),
            "active_boxes": active_boxes,
            "departed_boxes": departed_boxes,
            "boxes": active_boxes or departed_boxes,
            "application": application,
            "manifest": manifest,
            "reason": "" if active_boxes else (
                "该车辆的封箱清单已发车冻结" if departed_boxes
                else "没有班次/封箱号/交接人齐全的有效随车交接凭证，车上没有已装车封箱件"
            ),
        }

    def _register_box(self, rows: list[dict[str, Any]], p: dict[str, Any]) -> dict[str, Any]:
        label = box_label(p.get("box_no") or p.get("封箱号"))
        if not label:
            return {"ok": False, "message": "封箱出库必须提供封箱号"}
        existing = self._find_voucher(rows, box_no=label)
        if existing is not None:
            return {
                "ok": True, "voucher": existing,
                "message": f"{label}的随车交接凭证已存在（{existing.get('凭证编号')}），按同一封箱号不重复建箱",
            }
        next_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        shift = clean_text(p.get("shift") or p.get("班次"))
        dress_snapshot: dict[str, Any] = {}
        dress_id = p.get("dress_id") or p.get("试穿记录id")
        dress_code = clean_text(p.get("dress_code") or p.get("礼服登记编号") or p.get("登记编号"))
        dress = None
        if dress_id not in (None, ""):
            dress = store.find("dress_fitting", int(dress_id))
        if dress is None and dress_code:
            dress = next((r for r in store.rows("dress_fitting") if str(r.get("登记编号", "")).strip() == dress_code), None)
        if dress is not None:
            dress_snapshot = {
                "dress_id": dress["id"],
                "登记编号": dress.get("登记编号", ""),
                "礼服款式": dress.get("礼服款式", ""),
            }
        seal_no = clean_text(p.get("seal_no") or p.get("封签号")) or f"SEAL-{box_key(label)}"
        ts = now_str()
        voucher = {
            "id": next_id,
            "status": STATUS_PENDING,
            "pending": True,
            "abnormal": False,
            "凭证编号": f"SJ-HD-{datetime.now().strftime('%Y%m%d')}-{int(box_key(label) or next_id):04d}",
            "封箱号": label,
            "箱号": box_key(label),
            "班次": shift,
            "交接人": clean_text(p.get("handover_person") or p.get("交接人")),
            "当前司机": "",
            "当前车辆": "",
            "交接状态": "已出库封箱·待现场取件（未取件）",
            "封签状态": f"已封签（{seal_no}）",
            "回执状态": "回执未到",
            "发车状态": "未发车",
            "备注说明": clean_text(p.get("note") or p.get("备注说明")),
            "封签号": seal_no,
            "dress": dress_snapshot,
            "vehicle": None,
            "pickups": [],
            "receipts": [],
            "reassignments": [],
            "departure_application": None,
            "departure": None,
            "events": [],
            "created_at": ts,
            "updated_at": ts,
        }
        self._add_event(
            voucher, "封箱出库",
            clean_text(p.get("operator") or p.get("operator_name")) or (voucher["交接人"] or "试穿员"),
            f"礼服出库封箱 {label}，封签号 {seal_no}" + (f"，班次 {shift}" if shift else "（班次待现场交接确认）"),
        )
        rows.append(voucher)
        return {"ok": True, "voucher": voucher, "message": f"{label}已办理出库封箱并生成随车交接凭证（{voucher['凭证编号']}），等待现场取箱"}

    def _pickup(self, rows: list[dict[str, Any]], p: dict[str, Any]) -> dict[str, Any]:
        label = box_label(p.get("box_no") or p.get("封箱号"))
        shift = clean_text(p.get("shift") or p.get("班次"))
        handover_person = clean_text(p.get("handover_person") or p.get("交接人"))
        driver = clean_text(p.get("driver") or p.get("司机"))
        missing = [
            name for name, value in [
                ("班次", shift), ("封箱号", label), ("交接人", handover_person), ("司机", driver),
            ] if not value
        ]
        if missing:
            return {"ok": False, "message": f"现场取箱必须提供班次、封箱号和交接人（并指定运输司机）；缺少：{'、'.join(missing)}"}
        voucher = self._find_voucher(rows, box_no=label)
        if voucher is None:
            return {"ok": False, "message": f"未找到封箱号「{label}」的出库封箱记录，请先在礼服试穿办理封箱出库"}
        if voucher.get("departure") or voucher.get("status") == STATUS_DEPARTED:
            manifest = voucher.get("departure") or {}
            return {"ok": False, "message": f"{label}已随车辆「{manifest.get('vehicle_code', '')} {manifest.get('driver', '')}」发车，历史发车清单已冻结，不能再办理取箱或改派"}
        if voucher.get("status") == STATUS_DELIVERED:
            return {"ok": False, "message": f"{label}已凭有效签收送达，不能重复办理取箱（同一箱件只能有一个有效运输人）"}
        if voucher.get("status") == STATUS_TRANSIT and voucher.get("vehicle"):
            cur = voucher["vehicle"]
            return {
                "ok": False,
                "message": (
                    f"{label}已有有效运输人「{voucher.get('当前司机')}」"
                    f"（车辆 {cur.get('登记编号', '')}）；实际交给一辆车的箱件只能有一个有效运输人。"
                    "如需更换，请试穿员先到现场核实封签并从原司机手中收回实箱，再重新办理取箱。"
                ),
                "voucher": voucher,
            }
        vehicle = self._resolve_vehicle(
            p.get("vehicle_id") if p.get("vehicle_id") is not None else p.get("车辆id"),
            p,
        )
        vehicle_snap: dict[str, Any] = {}
        if vehicle is not None:
            vehicle_snap = {
                "vehicle_id": vehicle["id"],
                "登记编号": vehicle.get("登记编号", ""),
                "车辆型号": vehicle.get("车辆型号", ""),
                "司机安排": vehicle.get("司机安排", ""),
            }
            if clean_text(vehicle.get("司机安排")) and driver not in clean_text(vehicle.get("司机安排")) \
                    and clean_text(p.get("expect_driver") or p.get("核对司机")):
                return {"ok": False,
                        "message": f"车辆 {vehicle.get('登记编号')} 登记司机为「{vehicle.get('司机安排')}」，与现场交接司机「{driver}」不一致，请核对实际接手人"}
        else:
            vehicle_snap = {
                "vehicle_id": p.get("vehicle_id"),
                "登记编号": clean_text(p.get("vehicle_code") or p.get("vehicle_code_no")),
                "车辆型号": clean_text(p.get("vehicle_model") or p.get("车辆型号")),
                "司机安排": driver,
            }
        seal_intact = p.get("seal_intact", True)
        seal_intact = seal_intact is not False and str(seal_intact).casefold() not in ("false", "0", "否", "异常")
        seq = len(voucher.get("pickups", [])) + 1
        record = {
            "seq": seq,
            "班次": shift,
            "封箱号": voucher.get("封箱号", label),
            "交接人": handover_person,
            "driver": driver,
            **vehicle_snap,
            "at": clean_text(p.get("at")) or now_str(),
            "state": "有效领箱",
            "seal_intact": seal_intact,
            "note": clean_text(p.get("note") or p.get("备注说明")),
        }
        voucher.setdefault("pickups", []).append(record)
        voucher["status"] = STATUS_TRANSIT
        voucher["pending"] = True
        voucher["abnormal"] = not seal_intact
        voucher["班次"] = shift
        voucher["交接人"] = handover_person
        voucher["当前司机"] = driver
        voucher["当前车辆"] = " ".join(x for x in [vehicle_snap.get("登记编号"), vehicle_snap.get("车辆型号")] if x) or clean_text(p.get("当前车辆"))
        voucher["vehicle"] = vehicle_snap
        voucher["封签状态"] = "完好" if seal_intact else "封签异常（现场已记录）"
        voucher["回执状态"] = "回执未到"
        voucher["发车状态"] = "未发车（装货区）"
        voucher["交接状态"] = (
            f"已现场取箱：{shift} 班次 {label} 由交接人 {handover_person} 交 {driver}"
            + (f"（{vehicle_snap.get('登记编号')}）" if vehicle_snap.get("登记编号") else "")
            + "，等待封签回执与离场核对"
        )
        self._add_event(
            voucher, "现场取箱", f"{handover_person} → {driver}",
            f"核对三要素：班次={shift}、封箱号={label}、交接人={handover_person}；"
            f"箱件交 {driver}" + (f"，车辆 {vehicle_snap.get('登记编号')}" if vehicle_snap.get("登记编号") else ""),
        )
        return {"ok": True, "voucher": voucher, "pickup": record,
                "message": f"现场取箱已登记：{label}（{shift}）现由 {driver} 运输，是该箱唯一有效运输人"}

    def _active_pickup(self, voucher: dict[str, Any]) -> dict[str, Any] | None:
        active = [p for p in voucher.get("pickups", []) if p.get("state") == "有效领箱"]
        return active[-1] if active else None

    def _submit_receipt(self, rows: list[dict[str, Any]], p: dict[str, Any]) -> dict[str, Any]:
        label = box_label(p.get("box_no") or p.get("封箱号"))
        shift = clean_text(p.get("shift") or p.get("班次"))
        voucher = self._find_voucher(rows, box_no=label)
        if voucher is None:
            return {"ok": False, "message": f"未找到封箱号「{label}」的交接凭证，回执无法登记"}
        pickup = self._active_pickup(voucher)
        if pickup is None:
            return {"ok": False, "message": f"{label}没有有效领箱记录（箱子可能已被收回），封签回执不能确认该箱"}
        if not shift:
            return {"ok": False, "message": "封签回执必须提供回执班次，才能与领箱班次核对"}
        receipt_id = len(voucher.get("receipts", [])) + 1
        signer = clean_text(p.get("signer") or p.get("签收人")) or pickup.get("driver", "")
        seal_ok = p.get("seal_ok", True)
        seal_ok = seal_ok is not False and str(seal_ok).casefold() not in ("false", "0", "否", "异常")
        receipt = {
            "id": receipt_id,
            "回执编号": clean_text(p.get("receipt_no") or p.get("回执编号")) or f"HZ-{box_key(label)}-{receipt_id:02d}",
            "班次": shift,
            "封箱号": voucher.get("封箱号", label),
            "签收人": signer,
            "封签状态": "完好" if seal_ok else "异常",
            "seal_ok": seal_ok,
            "submitted_at": clean_text(p.get("submitted_at") or p.get("at")) or now_str(),
            "late": bool(p.get("late") or p.get("迟到")),
            "pickup_seq": pickup.get("seq"),
            "valid": None,
            "verified": False,
            "reason": "",
        }
        # 核心核对：回执班次必须与该箱当前有效领箱记录的班次一致。
        if shift != clean_text(pickup.get("班次")):
            receipt["valid"] = False
            receipt["reason"] = (
                f"班次不符：{label}领箱班次为「{pickup.get('班次')}」，回执班次为「{shift}」"
            )
            voucher.setdefault("receipts", []).append(receipt)
            voucher["abnormal"] = True
            voucher["回执状态"] = f"回执班次「{shift}」与领箱班次「{pickup.get('班次')}」不符·已驳回"
            self._add_event(
                voucher, "回执核对驳回", "调度/试穿员",
                f"收到{shift}班次回执，但{label}由{pickup.get('班次')}班次交接；另一班次的回执不能确认{label}",
            )
            return {
                "ok": False, "voucher": voucher, "receipt": receipt,
                "message": (
                    f"回执不能确认 {label}：该箱现场取箱班次为「{pickup.get('班次')}」，"
                    f"而回执属于「{shift}」班次；另一班次的回执不能确认 {label}。"
                ),
            }
        if signer and clean_text(pickup.get("driver")) and signer != clean_text(pickup.get("driver")):
            receipt["valid"] = False
            receipt["reason"] = f"签收人「{signer}」与领箱司机「{pickup.get('driver')}」不一致"
            voucher.setdefault("receipts", []).append(receipt)
            voucher["abnormal"] = True
            self._add_event(voucher, "回执核对驳回", "调度/试穿员", receipt["reason"])
            return {"ok": False, "voucher": voucher, "receipt": receipt,
                    "message": receipt["reason"] + f"，该回执不能确认 {label}"}
        receipt["valid"] = True
        voucher.setdefault("receipts", []).append(receipt)
        voucher["abnormal"] = not seal_ok
        voucher["回执状态"] = ("迟到封签回执已恢复·待核对" if receipt["late"] else "封签回执已到·待核对")
        self._add_event(
            voucher, "恢复迟到封签回执" if receipt["late"] else "提交封签回执",
            signer or "司机",
            f"回执 {receipt['回执编号']}：班次={shift}、封箱号={label}、签收人={signer}、封签={receipt['封签状态']}；"
            "班次与封箱号与领箱记录一致",
        )
        return {"ok": True, "voucher": voucher, "receipt": receipt,
                "message": f"{label}的封签回执已登记并通过班次/封箱号核对（{shift} 班次，签收人 {signer}），可继续核对签收"}

    def _verify_receipt(self, rows: list[dict[str, Any]], voucher_id: int, p: dict[str, Any]) -> dict[str, Any]:
        voucher = self._find_voucher(rows, vid=voucher_id)
        if voucher is None:
            return {"ok": False, "message": f"随车交接凭证 {voucher_id} 不存在"}
        pickup = self._active_pickup(voucher)
        valid_receipts = [
            r for r in voucher.get("receipts", [])
            if r.get("valid") is True and (pickup is None or r.get("pickup_seq") == pickup.get("seq"))
        ]
        if not valid_receipts:
            return {"ok": False, "message": f"{voucher.get('封箱号')} 尚无班次与封箱号一致的有效封签回执，不能核对签收"}
        receipt = valid_receipts[-1]
        if not receipt.get("seal_ok", True):
            voucher["abnormal"] = True
            return {"ok": False, "message": f"回执记载 {voucher.get('封箱号')} 封签异常，需试穿员现场复核后再签收"}
        receipt["verified"] = True
        receipt["verified_at"] = now_str()
        voucher["回执状态"] = "回执核验通过·签收有效"
        self._add_event(voucher, "核对封签回执", clean_text(p.get("operator")) or "试穿员",
                        f"核对 {receipt['回执编号']}：班次、{voucher.get('封箱号')}、签收人一致，封签完好，签收有效")
        vehicle = None
        snap = voucher.get("vehicle") or {}
        if snap.get("vehicle_id") is not None:
            vehicle = store.find("transport", int(snap["vehicle_id"]))
        eligibility = self._vehicle_eligibility(vehicle or {"id": -1}, [voucher]) if vehicle else None
        return {"ok": True, "voucher": voucher, "receipt": receipt, "eligibility": eligibility,
                "message": f"{voucher.get('封箱号')} 的封签回执核对通过，有资格的运输车辆为 "
                           f"{(vehicle or {}).get('登记编号', snap.get('登记编号', ''))} / {voucher.get('当前司机')}"}

    def _recover(self, rows: list[dict[str, Any]], voucher_id: int, p: dict[str, Any]) -> dict[str, Any]:
        voucher = self._find_voucher(rows, vid=voucher_id)
        if voucher is None:
            return {"ok": False, "message": f"随车交接凭证 {voucher_id} 不存在"}
        label = voucher.get("封箱号", "")
        if voucher.get("departure") or voucher.get("status") == STATUS_DEPARTED:
            return {"ok": False, "message": f"{label}已发车并冻结历史清单，不能从运输司机手中收回"}
        if voucher.get("status") == STATUS_DELIVERED:
            return {"ok": False, "message": f"{label}已凭有效签收送达，不能再收回"}
        pickup = self._active_pickup(voucher)
        if pickup is None or voucher.get("status") != STATUS_TRANSIT:
            return {"ok": False, "message": f"{label}当前不在运输司机保管中（状态：{voucher.get('交接状态')}），无需收回"}
        seal_intact = p.get("seal_intact", True)
        seal_intact = seal_intact is not False and str(seal_intact).casefold() not in ("false", "0", "否", "破损")
        operator = clean_text(p.get("operator") or p.get("交接人") or p.get("witness")) or voucher.get("交接人") or "试穿员"
        old_driver = pickup.get("driver", "")
        old_vehicle = {k: pickup.get(k) for k in ("vehicle_id", "登记编号", "车辆型号") if pickup.get(k) is not None}
        pickup["state"] = "已收回"
        pickup["recovered_at"] = now_str()
        pickup["recover_operator"] = operator
        pickup["seal_intact"] = seal_intact
        pickup["recover_note"] = clean_text(p.get("note") or p.get("备注说明"))
        voucher["status"] = STATUS_RECOVERED
        voucher["pending"] = True
        voucher["abnormal"] = not seal_intact
        voucher["last_driver"] = old_driver
        voucher["last_vehicle"] = old_vehicle
        voucher["vehicle"] = None
        voucher["当前司机"] = ""
        voucher["当前车辆"] = ""
        voucher["封签状态"] = "封签完好·现场复核" if seal_intact else "封签异常·现场已记录"
        voucher["回执状态"] = "原迟到回执随领箱关系终止，待重新交接"
        voucher["发车状态"] = "未发车（箱已收回试穿方）"
        voucher["交接状态"] = (
            f"试穿员现场核实封签{'仍完好' if seal_intact else '异常'}，已从{old_driver}手中收回实箱 {label}；"
            "箱子现为未交箱，可按实际接手人重新安排车辆取箱"
        )
        for receipt in voucher.get("receipts", []):
            if receipt.get("pickup_seq") == pickup.get("seq") and not receipt.get("verified"):
                receipt["superseded"] = True
        self._add_event(
            voucher, "现场收回实箱", operator,
            f"到装货区现场核实 {label} 封签{'完好' if seal_intact else '异常'}，"
            f"从 {old_driver} 手中收回实箱；原领箱记录置为「已收回」，不再是有效运输人",
        )
        return {"ok": True, "voucher": voucher,
                "message": f"已从 {old_driver} 手中收回 {label} 实箱（封签{'完好' if seal_intact else '异常'}），"
                           "该箱变为未交箱，可重新办理现场取箱安排给等候车辆"}

    def _witness_delivery(self, rows: list[dict[str, Any]], voucher_id: int, p: dict[str, Any]) -> dict[str, Any]:
        voucher = self._find_voucher(rows, vid=voucher_id)
        if voucher is None:
            return {"ok": False, "message": f"随车交接凭证 {voucher_id} 不存在"}
        label = voucher.get("封箱号", "")
        if voucher.get("departure") or voucher.get("status") == STATUS_DEPARTED:
            return {"ok": False, "message": f"{label}已发车，不能重复见证送达"}
        if voucher.get("status") == STATUS_DELIVERED:
            return {"ok": True, "voucher": voucher, "message": f"{label}已记录为有效签收送达，无需重复操作"}
        pickup = self._active_pickup(voucher)
        if pickup is None:
            return {"ok": False, "message": f"{label}没有有效领箱记录，不能见证送达"}
        seal_intact = p.get("seal_intact", True)
        seal_intact = seal_intact is not False and str(seal_intact).casefold() not in ("false", "0", "否", "破损")
        if not seal_intact:
            voucher["abnormal"] = True
            return {"ok": False, "message": f"现场核实 {label} 封签异常，不能见证有效签收送达，请先处置封签异常"}
        # 允许在见证动作里直接带来回执三要素，先做同样的班次/封箱号核对。
        if clean_text(p.get("shift") or p.get("班次")) or p.get("receipt"):
            receipt_payload = dict(p.get("receipt") or {})
            receipt_payload.update({
                "box_no": label,
                "shift": p.get("shift") or p.get("班次") or receipt_payload.get("shift"),
                "signer": p.get("signer") or p.get("签收人") or pickup.get("driver"),
                "seal_ok": True,
                "late": p.get("late", True),
            })
            submitted = self._submit_receipt(rows, receipt_payload)
            if not submitted.get("ok"):
                return submitted
        valid_receipts = [r for r in voucher.get("receipts", []) if r.get("valid") is True
                          and r.get("pickup_seq") == pickup.get("seq")]
        if not valid_receipts:
            return {"ok": False,
                    "message": f"见证送达需要 {label} 持有班次与封箱号一致的有效签收回执；请先登记/恢复封签回执"}
        receipt = valid_receipts[-1]
        receipt["verified"] = True
        receipt["verified_at"] = now_str()
        pickup["state"] = "已送达"
        pickup["delivered_at"] = now_str()
        voucher["status"] = STATUS_DELIVERED
        voucher["pending"] = False
        voucher["abnormal"] = False
        voucher["回执状态"] = "有效签收·已直接送达"
        voucher["发车状态"] = "已送达（不经发车冻结）"
        witness = clean_text(p.get("witness") or p.get("operator") or p.get("交接人")) or voucher.get("交接人") or "试穿员"
        voucher["交接状态"] = (
            f"试穿员 {witness} 现场核实封签完好，见证 {pickup.get('driver')} 持有效签收回执"
            f"（{receipt.get('班次')} 班次 / {receipt.get('回执编号')}）直接送达 {label}"
        )
        self._add_event(voucher, "见证有效签收送达", f"{witness} 见证 / {pickup.get('driver')} 送达",
                        f"{label} 封签完好，回执班次={receipt.get('班次')} 与领箱班次一致、签收人={receipt.get('签收人')}，"
                        "司机持有效签收直接送达；该箱唯一有效运输人确认为 " + str(pickup.get("driver")))
        return {"ok": True, "voucher": voucher, "receipt": receipt,
                "message": f"已见证 {pickup.get('driver')} 持有效签收将 {label} 直接送达，{pickup.get('driver')} 为该箱唯一有效运输人"}

    def _reassign(self, rows: list[dict[str, Any]], voucher_id: int, p: dict[str, Any]) -> dict[str, Any]:
        voucher = self._find_voucher(rows, vid=voucher_id)
        if voucher is None:
            return {"ok": False, "message": f"随车交接凭证 {voucher_id} 不存在"}
        label = voucher.get("封箱号", "")
        if voucher.get("departure") or voucher.get("status") == STATUS_DEPARTED:
            manifest = voucher.get("departure") or {}
            return {
                "ok": False,
                "message": (
                    f"{label}已随 {manifest.get('vehicle_code', '')} {manifest.get('driver', '')} 出发，"
                    "已出发的封箱清单保存原车辆和箱号（历史凭证冻结）；事后改派不能把正运输的一件从历史凭证抹掉"
                ),
            }
        target_vehicle = self._resolve_vehicle(
            p.get("vehicle_id") if p.get("vehicle_id") is not None else p.get("车辆id"),
            p,
        )
        to_driver = clean_text(p.get("to_driver") or p.get("driver") or p.get("目标司机"))
        to_code = clean_text(p.get("vehicle_code") or p.get("vehicle_code_no"))
        if target_vehicle is not None:
            to_driver = to_driver or clean_text(target_vehicle.get("司机安排"))
            to_code = to_code or clean_text(target_vehicle.get("登记编号"))
        record = {
            "id": len(voucher.get("reassignments", [])) + 1,
            "at": now_str(),
            "reason": clean_text(p.get("reason") or p.get("备注说明")) or "同一件礼服改派到达调度",
            "operator": clean_text(p.get("operator") or p.get("调度员")) or "调度·陈立",
            "to_vehicle_id": target_vehicle["id"] if target_vehicle else p.get("vehicle_id"),
            "to_vehicle_code": to_code,
            "to_driver": to_driver,
            "state": "待现场核对",
        }
        voucher.setdefault("reassignments", []).append(record)
        voucher["reassign_target"] = {
            "vehicle_id": record["to_vehicle_id"], "登记编号": to_code, "driver": to_driver,
        }
        current_driver = voucher.get("当前司机") or "（未取件）"
        voucher["交接状态"] = (
            f"改派已到调度：拟改派 {to_driver or '待定司机'}" + (f"（{to_code}）" if to_code else "")
            + f"；现场实际拿箱人仍为 {current_driver}，需核对后通过收回→重新取箱或见证送达落地"
        )
        self._add_event(
            voucher, "改派登记", record["operator"],
            f"同礼服改派到达调度，目标车辆 {to_code or '未指定'} / 目标司机 {to_driver or '未指定'}；"
            "改派只登记诉求，不覆盖实际领箱记录，不抹除历史凭证",
        )
        return {"ok": True, "voucher": voucher, "reassignment": record,
                "message": f"改派已登记（{label} → {to_driver or '目标司机'} {to_code}）；请先核对现场实际拿到 {label} 的人，"
                           "再由试穿员收回实箱并为目标车辆办理现场取箱，或见证原司机有效送达"}

    def _apply_departure_locked(
        self, rows: list[dict[str, Any]], vehicle_id: int | None, payload: dict[str, Any],
    ) -> dict[str, Any]:
        vehicle = store.find("transport", int(vehicle_id)) if vehicle_id is not None else None
        if vehicle is None:
            vehicle = self._resolve_vehicle(None, payload)
        if vehicle is None:
            return {"ok": False, "message": "未找到对应的婚车安排（车辆），无法申请发车"}
        vid = int(vehicle["id"])
        matched = [v for v in rows if self._vehicle_on_voucher(v, vehicle)]
        eligible = [v for v in matched if v.get("status") == STATUS_TRANSIT and not v.get("departure")
                    and self._active_pickup(v) is not None]
        code = clean_text(vehicle.get("登记编号"))
        driver = clean_text(vehicle.get("司机安排"))
        if not eligible:
            departed = [v for v in matched if v.get("departure")]
            if departed:
                return {"ok": True, "already": True,
                        "message": f"车辆「{code} {driver}」的封箱清单已离场发车，无需重复申请",
                        "eligibility": self._vehicle_eligibility(vehicle, rows)}
            return {
                "ok": False,
                "eligible": False,
                "vehicle_id": vid,
                "message": (
                    f"车辆「{code} / {driver}」没有礼服随车交接凭证：没有班次、封箱号、交接人齐全的已装车封箱件，"
                    "不能带箱出发。请核对现场实际拿箱人，并先在礼服试穿随车交接中办理现场取箱。"
                ),
                "eligibility": self._vehicle_eligibility(vehicle, rows),
            }
        app_no = f"FA-{datetime.now().strftime('%Y%m%d%H%M%S')}-{vid:02d}"
        lines = [{
            "voucher_id": v["id"],
            "凭证编号": v.get("凭证编号"),
            "封箱号": v.get("封箱号"),
            "班次": v.get("班次"),
            "交接人": v.get("交接人"),
            "封签号": v.get("封签号"),
        } for v in eligible]
        application = {
            "application_no": app_no,
            "vehicle_id": vid,
            "vehicle_code": code,
            "vehicle_model": vehicle.get("车辆型号", ""),
            "driver": driver,
            "applied_at": now_str(),
            "state": "待离场核对",
            "lines": lines,
        }
        boxes = [line["封箱号"] for line in lines]
        for v in eligible:
            v["departure_application"] = dict(application)
            v["发车状态"] = "已申请发车·待离场核对"
            v["交接状态"] = (
                f"司机 {driver} 就车辆 {code} 申请发车；调度凭随车交接凭证核对到 {('、'.join(boxes))}，"
                "等待车辆离场前实际交接核对"
            )
            self._add_event(
                v, "司机申请发车", driver,
                f"发车申请 {app_no}：申报随车封箱 {('、'.join(boxes))}；系统按礼服随车交接凭证核对领箱记录",
            )
        return {
            "ok": True, "application": application,
            "eligibility": self._vehicle_eligibility(vehicle, rows),
            "message": (
                f"车辆「{code} / {driver}」发车申请已受理：凭礼服随车交接凭证核对到 {len(lines)} 件箱"
                f"（{'、'.join(boxes)}），领箱三要素齐全，具备带箱出发资格；请在离场前完成实际交接核对并确认发车。"
            ),
        }

    def _confirm_departure_locked(
        self, rows: list[dict[str, Any]], vehicle_id: int | None, payload: dict[str, Any],
    ) -> dict[str, Any]:
        vehicle = store.find("transport", int(vehicle_id)) if vehicle_id is not None else None
        if vehicle is None:
            vehicle = self._resolve_vehicle(None, payload)
        if vehicle is None:
            return {"ok": False, "message": "未找到对应的婚车安排（车辆），无法核对发车"}
        vid = int(vehicle["id"])
        code = clean_text(vehicle.get("登记编号"))
        driver = clean_text(vehicle.get("司机安排"))
        pending = [
            v for v in rows
            if (v.get("departure_application") or {}).get("vehicle_id") == vid
            and v.get("departure_application", {}).get("state") == "待离场核对"
        ]
        if not pending:
            eligible = [v for v in rows if self._vehicle_on_voucher(v, vehicle)
                        and v.get("status") == STATUS_TRANSIT and not v.get("departure")]
            if not eligible:
                return {"ok": False, "message": f"车辆「{code} / {driver}」没有待核对的发车申请或有效随车凭证，不能确认发车"}
            # 没有显式申请也允许直接做离场核对（先补申请语义）。
            applied = self._apply_departure_locked(rows, vid, payload)
            if not applied.get("ok"):
                return applied
            pending = [v for v in rows
                       if (v.get("departure_application") or {}).get("vehicle_id") == vid]
        # 离场前核对实际交接：当前保管关系必须仍指向本车，且领箱记录有效。
        for v in pending:
            pickup = self._active_pickup(v)
            snap = v.get("vehicle") or {}
            if pickup is None:
                return {"ok": False,
                        "message": f"离场核对失败：{v.get('封箱号')} 的领箱记录已失效（箱子可能已被收回），车辆 {code} 不能带该箱发车"}
            if snap.get("vehicle_id") is not None and int(snap["vehicle_id"]) != vid:
                return {"ok": False,
                        "message": f"离场核对失败：{v.get('封箱号')} 当前实际交接车辆已不是 {code}，请重新核对"}
            if driver and clean_text(pickup.get("driver")) and driver != clean_text(pickup.get("driver")):
                return {"ok": False,
                        "message": f"离场核对失败：{v.get('封箱号')} 领箱司机为 {pickup.get('driver')}，与申请发车司机 {driver} 不一致"}
        manifest_no = f"FC-{datetime.now().strftime('%Y%m%d%H%M%S')}-{vid:02d}"
        lines = [{
            "voucher_id": v["id"],
            "凭证编号": v.get("凭证编号"),
            "封箱号": v.get("封箱号"),
            "箱号": v.get("箱号"),
            "班次": v.get("班次"),
            "交接人": v.get("交接人"),
            "封签号": v.get("封签号"),
            "领箱司机": (self._active_pickup(v) or {}).get("driver", v.get("当前司机")),
        } for v in pending]
        manifest = {
            "manifest_no": manifest_no,
            "vehicle_id": vid,
            "vehicle_code": code,
            "vehicle_model": vehicle.get("车辆型号", ""),
            "driver": driver,
            "applied_at": (pending[0].get("departure_application") or {}).get("applied_at"),
            "checked_at": now_str(),
            "departed_at": now_str(),
            "lines": lines,
            "frozen": True,
        }
        boxes = [line["封箱号"] for line in lines]
        for v in pending:
            app = v.get("departure_application") or {}
            app["state"] = "已发车"
            v["departure_application"] = app
            v["departure"] = dict(manifest)
            v["status"] = STATUS_DEPARTED
            v["pending"] = False
            v["abnormal"] = False
            v["发车状态"] = f"已发车（{manifest_no} 历史清单冻结）"
            v["交接状态"] = (
                f"离场核对实际交接一致，车辆 {code} / {driver} 已带 {'、'.join(boxes)} 出发；"
                "已出发封箱清单保存原车辆和箱号，事后改派不得抹除"
            )
            self._add_event(
                v, "离场核对并确认发车", clean_text(payload.get("operator") or payload.get("调度员")) or "婚车调度·陈立",
                f"核对班次/封箱号/交接人/司机与实际一致；放行 {code}（{driver}），冻结清单 {manifest_no}："
                + "、".join(f"{line['封箱号']}@{line['班次']}" for line in lines),
            )
        return {"ok": True, "manifest": manifest,
                "message": f"离场核对通过：车辆「{code} / {driver}」已携带 {'、'.join(boxes)} 发车；"
                           f"封箱清单 {manifest_no} 已保存原车辆与箱号并冻结"}

    # ------------------------------------------------------------------
    # 跨模块同步：把权威交接结果写回礼服试穿 / 婚车调度记录
    # ------------------------------------------------------------------
    def sync_pages(self) -> None:
        vouchers = list(store.rows(self.MODULE))
        self._sync_dress_fitting(vouchers)
        self._sync_transport(vouchers)

    @staticmethod
    def _upsert_module_rows(module: str, seeds: list[dict[str, Any]]) -> None:
        with store.edit(module):
            rows = store.rows(module)
            by_id = {int(r.get("id", 0)): r for r in rows}
            for seed in seeds:
                target = by_id.get(int(seed["id"]))
                if target is None:
                    rows.append(copy.deepcopy(seed))
                else:
                    target.clear()
                    target.update(copy.deepcopy(seed))

    def _sync_dress_fitting(self, vouchers: list[dict[str, Any]]) -> None:
        with store.edit("dress_fitting"):
            for row in store.rows("dress_fitting"):
                linked = [
                    v for v in vouchers
                    if (v.get("dress") or {}).get("dress_id") == row.get("id")
                    or ((v.get("dress") or {}).get("登记编号")
                        and (v.get("dress") or {}).get("登记编号") == row.get("登记编号"))
                ]
                if not linked:
                    continue
                # 同一试穿记录关联多箱时，按凭证 id 取最新一箱的当前关系作为主展示，
                # 箱号列聚合全部封箱号。
                primary = max(linked, key=lambda v: int(v.get("id", 0)))
                boxes = "、".join(v.get("封箱号", "") for v in linked if v.get("封箱号"))
                if primary["status"] == STATUS_PENDING:
                    driver_text = "未取件"
                elif primary["status"] == STATUS_RECOVERED:
                    driver_text = f"已收回·待重新安排（原接手 {primary.get('last_driver') or '司机'}）"
                elif primary["status"] in (STATUS_TRANSIT, STATUS_DEPARTED, STATUS_DELIVERED):
                    driver_text = primary.get("当前司机") or (primary.get("departure") or {}).get("driver") or ""
                else:
                    driver_text = ""
                row["随车箱号"] = boxes
                row["交接司机"] = driver_text
                row["交接状态"] = primary.get("交接状态", "")

    def _sync_transport(self, vouchers: list[dict[str, Any]]) -> None:
        with store.edit("transport"):
            for row in store.rows("transport"):
                rid = int(row.get("id", 0))
                driver_name = clean_text(row.get("司机安排"))
                linked = [v for v in vouchers if self._vehicle_ever_on_voucher(v, row)]
                active = [
                    v for v in linked
                    if v.get("status") == STATUS_TRANSIT and not v.get("departure")
                    and self._vehicle_on_voucher(v, row)
                ]
                departed = [
                    v for v in linked
                    if v.get("departure") and int((v.get("departure") or {}).get("vehicle_id", -1)) == rid
                ]
                recovered_here = [
                    v for v in linked
                    if v.get("status") == STATUS_RECOVERED and any(
                        p.get("state") == "已收回"
                        and (
                            (p.get("vehicle_id") is not None and int(p.get("vehicle_id")) == rid)
                            or (driver_name and clean_text(p.get("driver")) == driver_name)
                        )
                        for p in v.get("pickups", [])
                    )
                ]
                if active:
                    boxes = "、".join(v.get("封箱号", "") for v in active)
                    drivers = "、".join(sorted({
                        v.get("当前司机") or (self._active_pickup(v) or {}).get("driver", "")
                        for v in active if v.get("当前司机") or self._active_pickup(v)
                    }))
                    row["随车箱号"] = boxes
                    row["交接司机"] = drivers or clean_text(row.get("司机安排"))
                    row["交接状态"] = f"凭随车交接凭证可带箱发车：{boxes}"
                elif departed:
                    boxes = "、".join(v.get("封箱号", "") for v in departed)
                    manifest = departed[-1].get("departure") or {}
                    row["随车箱号"] = boxes
                    row["交接司机"] = manifest.get("driver") or clean_text(row.get("司机安排"))
                    row["交接状态"] = f"已发车，历史清单 {manifest.get('manifest_no', '')} 冻结：{boxes}"
                elif recovered_here:
                    boxes = "、".join(v.get("封箱号", "") for v in recovered_here)
                    row["随车箱号"] = ""
                    row["交接司机"] = "未办理有效交接"
                    row["交接状态"] = f"{boxes} 已由试穿员到现场核实封签后收回，本车无在运箱件，不能凭旧领箱记录发车"
                else:
                    row["随车箱号"] = ""
                    row["交接司机"] = "未办理随车交接"
                    row["交接状态"] = "无礼服随车交接凭证，不能带箱发车"


# 单例：路由与其他模块服务共用同一领域对象。
handover_service = DressHandoverService()
