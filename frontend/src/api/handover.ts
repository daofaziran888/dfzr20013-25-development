/** 礼服随车交接接口封装：所有写操作返回统一的 { ok, message, ... }。 */
import { request } from './client'
import type { HandoverResult, HandoverState } from '@/data/handover'

async function post<T = HandoverResult>(path: string, body: Record<string, unknown> = {}): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  if (!response.ok) {
    throw new Error(`交接接口返回 ${response.status}，操作未送达`)
  }
  return (await response.json()) as T
}

async function get<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) throw new Error(`交接数据读取失败（${response.status}）`)
  return (await response.json()) as T
}

export function loadHandoverState(): Promise<HandoverState> {
  return get<HandoverState>('/api/handover/state')
}

export function registerBox(values: Record<string, unknown>): Promise<HandoverResult> {
  return post('/api/handover/boxes', values)
}

export function createPickup(values: Record<string, unknown>): Promise<HandoverResult> {
  return post('/api/handover/pickups', values)
}

export function submitReceipt(values: Record<string, unknown>): Promise<HandoverResult> {
  return post('/api/handover/receipts', values)
}

export function verifyReceipt(voucherId: number, values: Record<string, unknown> = {}): Promise<HandoverResult> {
  return post(`/api/handover/vouchers/${voucherId}/verify-receipt`, values)
}

export function recoverBox(voucherId: number, values: Record<string, unknown> = {}): Promise<HandoverResult> {
  return post(`/api/handover/vouchers/${voucherId}/recover`, values)
}

export function witnessDelivery(voucherId: number, values: Record<string, unknown>): Promise<HandoverResult> {
  return post(`/api/handover/vouchers/${voucherId}/witness-delivery`, values)
}

export function reassignVoucher(voucherId: number, values: Record<string, unknown>): Promise<HandoverResult> {
  return post(`/api/handover/vouchers/${voucherId}/reassign`, values)
}

export function applyDeparture(vehicleId: number, values: Record<string, unknown> = {}): Promise<HandoverResult> {
  return post(`/api/handover/vehicles/${vehicleId}/apply-departure`, values)
}

export function confirmDeparture(vehicleId: number, values: Record<string, unknown> = {}): Promise<HandoverResult> {
  return post(`/api/handover/vehicles/${vehicleId}/confirm-departure`, values)
}

export function resetHandoverScenario(): Promise<HandoverResult & { state?: HandoverState }> {
  return post('/api/handover/reset', {})
}
