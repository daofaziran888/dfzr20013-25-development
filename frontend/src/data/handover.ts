/** 礼服随车交接：凭证、领箱记录、回执、改派、发车清单与资格核对的类型。 */

export interface HandoverEvent {
  at: string
  action: string
  actor?: string
  detail?: string
  voucher_id?: number
  封箱号?: string
}

export interface PickupRecord {
  seq: number
  班次: string
  封箱号: string
  交接人: string
  driver: string
  vehicle_id?: number | string | null
  登记编号?: string
  车辆型号?: string
  at: string
  state: string
  seal_intact?: boolean
  note?: string
  voucher_id?: number
  凭证编号?: string
  recovered_at?: string
  recover_operator?: string
}

export interface ReceiptRecord {
  id: number
  回执编号: string
  班次: string
  封箱号: string
  签收人: string
  封签状态: string
  seal_ok: boolean
  submitted_at: string
  late?: boolean
  pickup_seq?: number
  valid: boolean | null
  verified?: boolean
  verified_at?: string
  reason?: string
  superseded?: boolean
}

export interface ReassignRecord {
  id: number
  at: string
  reason?: string
  operator?: string
  to_vehicle_id?: number | string | null
  to_vehicle_code?: string
  to_driver?: string
  state: string
}

export interface DepartureLine {
  voucher_id: number
  凭证编号: string
  封箱号: string
  箱号?: string
  班次: string
  交接人: string
  封签号?: string
  领箱司机?: string
}

export interface DepartureManifest {
  manifest_no: string
  vehicle_id: number
  vehicle_code: string
  vehicle_model?: string
  driver: string
  applied_at?: string
  checked_at?: string
  departed_at: string
  lines: DepartureLine[]
  frozen: boolean
}

export interface DepartureApplication {
  application_no: string
  vehicle_id: number
  vehicle_code: string
  vehicle_model?: string
  driver: string
  applied_at: string
  state: string
  lines: DepartureLine[]
}

export interface HandoverVoucher {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  凭证编号: string
  封箱号: string
  箱号?: string
  班次: string
  交接人: string
  当前司机: string
  当前车辆: string
  交接状态: string
  封签状态: string
  回执状态: string
  发车状态: string
  备注说明?: string
  封签号?: string
  dress?: { dress_id?: number; 登记编号?: string; 礼服款式?: string }
  vehicle?: {
    vehicle_id?: number
    登记编号?: string
    车辆型号?: string
    司机安排?: string
  } | null
  last_driver?: string
  last_vehicle?: Record<string, unknown>
  reassign_target?: { vehicle_id?: number | string; 登记编号?: string; driver?: string }
  pickups: PickupRecord[]
  receipts: ReceiptRecord[]
  reassignments: ReassignRecord[]
  departure_application: DepartureApplication | null
  departure: DepartureManifest | null
  events: HandoverEvent[]
  created_at?: string
  updated_at?: string
  [field: string]: unknown
}

export interface TransportVehicleRow {
  id: number
  status: string
  车辆型号: string
  司机安排: string
  接送路线?: string
  到达时间?: string
  登记编号: string
  负责人?: string
  随车箱号?: string
  交接司机?: string
  交接状态?: string
  [field: string]: unknown
}

export interface DressRow {
  id: number
  status: string
  礼服款式: string
  登记编号: string
  负责人?: string
  随车箱号?: string
  交接司机?: string
  交接状态?: string
  [field: string]: unknown
}

export interface VehicleEligibility {
  vehicle_id: number
  vehicle_code: string
  vehicle_model: string
  driver: string
  eligible: boolean
  active_boxes: string[]
  departed_boxes: string[]
  boxes: string[]
  application: DepartureApplication | null
  manifest: DepartureManifest | null
  reason: string
}

export interface HandoverState {
  ok: boolean
  shifts: string[]
  vouchers: HandoverVoucher[]
  vehicles: TransportVehicleRow[]
  dresses: DressRow[]
  pickup_records: PickupRecord[]
  events: HandoverEvent[]
  manifests: DepartureManifest[]
  eligibility: VehicleEligibility[]
}

export interface HandoverResult {
  ok: boolean
  message: string
  voucher?: HandoverVoucher
  receipt?: ReceiptRecord
  pickup?: PickupRecord
  application?: DepartureApplication
  manifest?: DepartureManifest
  eligibility?: VehicleEligibility
  reassignment?: ReassignRecord
  state?: HandoverState
  [key: string]: unknown
}

export interface HandoverActionInput {
  [key: string]: unknown
}
