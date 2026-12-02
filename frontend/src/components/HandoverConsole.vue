<template>
  <section class="handover-console" data-testid="handover-console" :data-embedded="embedded ? 'true' : 'false'">
    <div class="ho-toolbar">
      <div>
        <h3 class="ho-title">{{ embedded ? '礼服随车交接同步面板' : '礼服随车交接凭证台' }}</h3>
        <p class="ho-sub">
          出库封箱件凭「班次 + 封箱号 + 交接人」现场交给婚车司机；回执班次必须与领箱班次一致；
          婚车调度凭凭证决定哪辆车可以带箱发车，已发车清单冻结原车辆与箱号。
        </p>
      </div>
      <div class="ho-tool-actions">
        <button class="btn primary" data-testid="handover-open-box" type="button" @click="openModal('box')">
          封箱出库登记
        </button>
        <button class="btn" data-testid="handover-refresh" type="button" @click="reload">刷新交接状态</button>
        <button class="btn ghost" data-testid="handover-reset" type="button" @click="doReset">恢复演练场景</button>
      </div>
    </div>

    <p v-if="errorMessage" class="ho-alert ho-alert-error" role="alert" data-testid="handover-error">{{ errorMessage }}</p>
    <p v-else-if="noticeMessage" class="ho-alert ho-alert-ok" role="status" data-testid="handover-notice">{{ noticeMessage }}</p>
    <p v-if="loading" class="ho-loading" data-testid="handover-loading">正在读取随车交接状态…</p>

    <div class="ho-stats" data-testid="handover-stats">
      <div class="ho-stat"><span>交接凭证</span><strong>{{ state?.vouchers.length ?? 0 }}</strong></div>
      <div class="ho-stat"><span>已装车运输</span><strong>{{ transitCount }}</strong></div>
      <div class="ho-stat"><span>未取件</span><strong>{{ pendingCount }}</strong></div>
      <div class="ho-stat"><span>已发车清单</span><strong>{{ state?.manifests.length ?? 0 }}</strong></div>
      <div class="ho-stat"><span>已签收送达</span><strong>{{ deliveredCount }}</strong></div>
      <div class="ho-stat" :class="{ 'ho-stat-warn': abnormalCount > 0 }"><span>异常/回执驳回</span><strong>{{ abnormalCount }}</strong></div>
    </div>

    <!-- 车辆发车核对：两位司机分别申请，系统按凭证资格放行 -->
    <div class="ho-card" data-testid="handover-vehicles">
      <div class="ho-card-head">
        <h4>婚车发车核对（凭礼服随车交接凭证）</h4>
        <span class="ho-hint">两车都在装货区时，两位司机可分别申请发车；没有有效凭证箱件的车辆会被驳回</span>
      </div>
      <div class="ho-vehicle-grid">
        <article
          v-for="veh in state?.vehicles ?? []"
          :key="veh.id"
          class="ho-vehicle"
          :data-testid="`vehicle-card-${veh.id}`"
          :data-eligible="eligibilityOf(veh.id)?.eligible ? 'true' : 'false'"
        >
          <div class="ho-vehicle-title">
            <span class="ho-code">{{ veh.登记编号 }}</span>
            <span class="ho-driver">{{ veh.司机安排 }}</span>
            <span class="ho-badge" :class="badgeClass(veh.id)" data-testid="vehicle-badge">{{ badgeText(veh.id) }}</span>
          </div>
          <div class="ho-vehicle-model">{{ veh.车辆型号 }}</div>
          <div class="ho-vehicle-route">{{ veh.接送路线 }}</div>
          <div class="ho-vehicle-boxes" :data-testid="`vehicle-boxes-${veh.id}`">
            随车箱件：
            <b v-if="eligibilityOf(veh.id)?.boxes?.length">{{ eligibilityOf(veh.id)!.boxes.join('、') }}</b>
            <span v-else class="ho-muted">无有效凭证箱件（未取件或已收回）</span>
          </div>
          <div
            v-if="eligibilityOf(veh.id)?.manifest"
            class="ho-manifest-line"
            :data-testid="`vehicle-manifest-${veh.id}`"
          >
            冻结清单 {{ eligibilityOf(veh.id)!.manifest!.manifest_no }}：
            原车辆 {{ veh.登记编号 }} / {{ eligibilityOf(veh.id)!.manifest!.driver }} 携带
            {{ eligibilityOf(veh.id)!.manifest!.lines.map((l) => l.封箱号).join('、') }}
            （原车辆与箱号已保存，事后改派不抹除）
          </div>
          <div class="ho-vehicle-actions">
            <button
              class="btn primary"
              type="button"
              :data-testid="`apply-departure-${veh.id}`"
              :disabled="busy"
              @click="applyDeparture(veh.id)"
            >
              司机申请发车
            </button>
            <button
              class="btn"
              type="button"
              :data-testid="`confirm-departure-${veh.id}`"
              :disabled="busy || !hasPendingApplication(veh.id)"
              @click="confirmDeparture(veh.id)"
            >
              离场核对发车
            </button>
          </div>
        </article>
      </div>
    </div>

    <!-- 凭证与箱件操作 -->
    <div class="ho-card">
      <div class="ho-card-head">
        <h4>礼服随车交接凭证 / 封箱清单</h4>
        <span class="ho-hint">现场取箱必须提供班次、封箱号和交接人；另一班次的回执不能确认本箱</span>
      </div>
      <div class="table-scroll">
        <table class="data-table ho-table">
          <thead>
            <tr>
              <th>凭证编号</th>
              <th>封箱号</th>
              <th>班次</th>
              <th>交接人</th>
              <th>当前司机 / 车辆</th>
              <th>交接状态</th>
              <th>封签 / 回执</th>
              <th>发车状态</th>
              <th>交接操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="v in state?.vouchers ?? []"
              :key="v.id"
              :data-testid="`voucher-row-${v.id}`"
              :data-box="v.封箱号"
              :data-status="v.status"
            >
              <td class="ho-nowrap">{{ v.凭证编号 }}</td>
              <td><b :data-testid="`box-no-${v.箱号 ?? v.id}`">{{ v.封箱号 }}</b></td>
              <td>{{ v.班次 || '—' }}</td>
              <td>{{ v.交接人 || '—' }}</td>
              <td>
                <template v-if="v.当前司机">
                  {{ v.当前司机 }}<br /><span class="ho-muted">{{ v.当前车辆 }}</span>
                </template>
                <span v-else class="ho-muted">
                  {{ v.status === '已收回' ? `已收回（原接手 ${v.last_driver ?? '司机'}）` : '未取件' }}
                </span>
              </td>
              <td class="ho-status-cell">{{ v.交接状态 }}</td>
              <td>
                {{ v.封签状态 }}<br />
                <span :class="receiptClass(v)">{{ v.回执状态 }}</span>
              </td>
              <td class="ho-nowrap">{{ v.发车状态 }}</td>
              <td class="row-actions ho-actions">
                <button
                  class="link"
                  type="button"
                  :data-testid="`pickup-open-${v.id}`"
                  :aria-label="`为 ${v.封箱号} 办理现场取箱或重新交接`"
                  @click="openModal('pickup', v)"
                >
                  现场取箱/重新交接
                </button>
                <button
                  class="link"
                  type="button"
                  :data-testid="`receipt-open-${v.id}`"
                  :aria-label="`提交或恢复 ${v.封箱号} 的封签回执`"
                  @click="openModal('receipt', v)"
                >
                  提交/恢复回执
                </button>
                <button class="link" type="button" :data-testid="`verify-${v.id}`" @click="verifyReceipt(v)">
                  核对回执
                </button>
                <button
                  class="link ho-link-danger"
                  type="button"
                  :data-testid="`recover-open-${v.id}`"
                  :aria-label="`从司机手中收回 ${v.封箱号} 实箱`"
                  @click="openModal('recover', v)"
                >
                  收回实箱
                </button>
                <button
                  class="link"
                  type="button"
                  :data-testid="`witness-open-${v.id}`"
                  :aria-label="`见证 ${v.封箱号} 持有效签收直接送达`"
                  @click="openModal('witness', v)"
                >
                  见证送达
                </button>
                <button
                  class="link"
                  type="button"
                  :data-testid="`reassign-open-${v.id}`"
                  :aria-label="`登记 ${v.封箱号} 的改派`"
                  @click="openModal('reassign', v)"
                >
                  改派登记
                </button>
              </td>
            </tr>
            <tr v-if="!state?.vouchers.length">
              <td colspan="9" class="empty-state">暂无随车交接凭证，可先办理封箱出库登记</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="ho-grid-2">
      <div class="ho-card">
        <div class="ho-card-head"><h4>领箱记录（现场实际接手人）</h4></div>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>封箱号</th><th>班次</th><th>交接人</th><th>领箱司机</th><th>车辆</th><th>记录状态</th><th>时间</th></tr>
            </thead>
            <tbody>
              <tr
                v-for="(p, i) in state?.pickup_records ?? []"
                :key="`${p.voucher_id}-${p.seq}-${i}`"
                data-testid="pickup-record"
              >
                <td><b>{{ p.封箱号 }}</b></td>
                <td>{{ p.班次 }}</td>
                <td>{{ p.交接人 }}</td>
                <td>{{ p.driver }}</td>
                <td>{{ p.登记编号 || '—' }}</td>
                <td>
                  <span class="ho-tag" :class="p.state === '有效领箱' ? 'tag-active' : p.state === '已收回' ? 'tag-closed' : 'tag-done'">
                    {{ p.state }}
                  </span>
                </td>
                <td class="ho-nowrap">{{ p.at }}</td>
              </tr>
              <tr v-if="!state?.pickup_records.length">
                <td colspan="7" class="empty-state">暂无领箱记录</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="ho-card">
        <div class="ho-card-head"><h4>已出发封箱清单（历史凭证 · 冻结）</h4></div>
        <p v-if="!state?.manifests.length" class="ho-muted ho-empty">尚无车辆离场发车，发车后这里保存原车辆与箱号快照。</p>
        <article v-for="m in state?.manifests ?? []" :key="m.manifest_no" class="ho-manifest" data-testid="manifest-card">
          <div class="ho-manifest-head">
            <b>{{ m.manifest_no }}</b> · {{ m.vehicle_code }} / {{ m.driver }} · 发车 {{ m.departed_at }}
          </div>
          <ul>
            <li v-for="l in m.lines" :key="l.voucher_id">
              {{ l.封箱号 }}（{{ l.班次 }} 班次；交接人 {{ l.交接人 }}；封签 {{ l.封签号 || '—' }}；领箱司机 {{ l.领箱司机 || m.driver }}）
            </li>
          </ul>
        </article>
      </div>
    </div>

    <div class="ho-card">
      <div class="ho-card-head"><h4>交接事件流水</h4></div>
      <ol class="ho-events" data-testid="handover-events">
        <li v-for="(e, i) in reversedEvents" :key="`${e.at}-${i}`">
          <time>{{ e.at }}</time>
          <span class="ho-event-action">{{ e.action }}</span>
          <span class="ho-event-actor">{{ e.actor }}</span>
          <span class="ho-event-detail">{{ e.detail }}</span>
        </li>
      </ol>
    </div>

    <!-- 各类交接操作弹窗 -->
    <div v-if="modalKind" class="modal-backdrop" data-testid="handover-modal" @click.self="closeModal">
      <form class="modal ho-modal" data-testid="handover-modal-form" @submit.prevent="submitModal">
        <h3>{{ modalTitle }}</h3>
        <p v-if="modalError" class="ho-alert ho-alert-error" role="alert" data-testid="handover-modal-error">{{ modalError }}</p>

        <!-- 封箱出库登记 -->
        <template v-if="modalKind === 'box'">
          <label class="create-field"><span>封箱号 *</span>
            <input v-model="form.box_no" data-testid="ho-field-box" placeholder="如 7号箱 或 7" required />
          </label>
          <label class="create-field"><span>出库班次</span>
            <input v-model="form.shift" list="ho-shift-list" data-testid="ho-field-shift" placeholder="早班 / 中班 / 晚班" />
          </label>
          <label class="create-field"><span>关联礼服登记编号</span>
            <input v-model="form.dress_code" data-testid="ho-field-dress-code" placeholder="如 DRES-0004" />
          </label>
          <label class="create-field"><span>封签号</span>
            <input v-model="form.seal_no" data-testid="ho-field-seal-no" placeholder="留空自动生成" />
          </label>
          <label class="create-field"><span>登记人</span>
            <input v-model="form.operator" data-testid="ho-field-operator" />
          </label>
        </template>

        <!-- 现场取箱 / 重新交接 -->
        <template v-else-if="modalKind === 'pickup'">
          <p class="ho-modal-tip">现场取箱必须核对并填写 <b>班次、封箱号、交接人</b>，并指定运输司机/车辆；同一箱件只能有一个有效运输人。</p>
          <label class="create-field"><span>班次 *</span>
            <input v-model="form.shift" list="ho-shift-list" data-testid="ho-field-shift" required />
          </label>
          <label class="create-field"><span>封箱号 *</span>
            <input v-model="form.box_no" data-testid="ho-field-box" required />
          </label>
          <label class="create-field"><span>交接人（礼服试穿方）*</span>
            <input v-model="form.handover_person" data-testid="ho-field-person" placeholder="如 试穿员·周敏" required />
          </label>
          <label class="create-field"><span>运输车辆</span>
            <select v-model="form.vehicle_id" data-testid="ho-field-vehicle" @change="onVehicleChange">
              <option value="">不关联车辆（仅登记司机）</option>
              <option v-for="veh in state?.vehicles ?? []" :key="veh.id" :value="String(veh.id)">
                {{ veh.登记编号 }}｜{{ veh.司机安排 }}｜{{ veh.车辆型号 }}
              </option>
            </select>
          </label>
          <label class="create-field"><span>领箱司机 *</span>
            <input v-model="form.driver" data-testid="ho-field-driver" placeholder="如 司机甲 / 司机乙" required />
          </label>
        </template>

        <!-- 提交 / 恢复封签回执 -->
        <template v-else-if="modalKind === 'receipt'">
          <p class="ho-modal-tip">回执按 <b>班次 + 封箱号 + 签收人</b> 与当前有效领箱记录核对；<b>另一班次的回执不能确认该箱</b>。</p>
          <label class="create-field"><span>回执班次 *</span>
            <input v-model="form.shift" list="ho-shift-list" data-testid="ho-field-receipt-shift" required />
          </label>
          <label class="create-field"><span>封箱号 *</span>
            <input v-model="form.box_no" data-testid="ho-field-receipt-box" required />
          </label>
          <label class="create-field"><span>签收司机</span>
            <input v-model="form.signer" data-testid="ho-field-receipt-signer" />
          </label>
          <label class="create-field"><span>回执编号</span>
            <input v-model="form.receipt_no" data-testid="ho-field-receipt-no" placeholder="留空自动生成" />
          </label>
          <label class="ho-check"><input type="checkbox" v-model="form.seal_ok" data-testid="ho-field-seal-ok" /> 封签完好</label>
          <label class="ho-check"><input type="checkbox" v-model="form.late" data-testid="ho-field-receipt-late" /> 该回执为迟到后恢复</label>
        </template>

        <!-- 收回实箱 -->
        <template v-else-if="modalKind === 'recover'">
          <p class="ho-modal-tip">试穿员到装货区现场核实封签仍好后，可从当前司机手中收回实箱；原领箱记录置为「已收回」并保留，箱子变为未交箱，可重新安排车辆。</p>
          <label class="create-field"><span>现场收回人</span>
            <input v-model="form.operator" data-testid="ho-field-recover-operator" />
          </label>
          <label class="ho-check"><input type="checkbox" v-model="form.seal_intact" data-testid="ho-field-recover-seal" /> 现场核实封签完好</label>
          <label class="create-field"><span>备注</span>
            <input v-model="form.note" data-testid="ho-field-recover-note" />
          </label>
        </template>

        <!-- 见证有效签收直接送达 -->
        <template v-else-if="modalKind === 'witness'">
          <p class="ho-modal-tip">现场核实封签完好后，见证当前司机持与领箱班次一致的有效签收回执直接送达；该司机确认为本箱唯一有效运输人。</p>
          <label class="create-field"><span>见证人（试穿员）</span>
            <input v-model="form.witness" data-testid="ho-field-witness" />
          </label>
          <label class="create-field"><span>签收回执班次 *</span>
            <input v-model="form.shift" list="ho-shift-list" data-testid="ho-field-witness-shift" required />
          </label>
          <label class="create-field"><span>签收司机</span>
            <input v-model="form.signer" data-testid="ho-field-witness-signer" />
          </label>
          <label class="ho-check"><input type="checkbox" v-model="form.seal_intact" data-testid="ho-field-witness-seal" /> 现场核实封签完好</label>
          <label class="ho-check"><input type="checkbox" v-model="form.late" data-testid="ho-field-witness-late" /> 回执迟到后恢复</label>
        </template>

        <!-- 改派登记 -->
        <template v-else-if="modalKind === 'reassign'">
          <p class="ho-modal-tip">改派只登记调度诉求，<b>不会</b>覆盖现场实际拿箱人；需先核对谁拿到箱，再通过「收回实箱 → 现场取箱」落地，或见证原司机送达。已发车箱件禁止改派。</p>
          <label class="create-field"><span>目标车辆</span>
            <select v-model="form.vehicle_id" data-testid="ho-field-reassign-vehicle" @change="onVehicleChange">
              <option value="">请选择改派目标车辆</option>
              <option v-for="veh in state?.vehicles ?? []" :key="veh.id" :value="String(veh.id)">
                {{ veh.登记编号 }}｜{{ veh.司机安排 }}｜{{ veh.车辆型号 }}
              </option>
            </select>
          </label>
          <label class="create-field"><span>目标司机</span>
            <input v-model="form.to_driver" data-testid="ho-field-reassign-driver" />
          </label>
          <label class="create-field"><span>改派原因</span>
            <input v-model="form.reason" data-testid="ho-field-reassign-reason" />
          </label>
          <label class="create-field"><span>调度员</span>
            <input v-model="form.operator" data-testid="ho-field-reassign-operator" />
          </label>
        </template>

        <datalist id="ho-shift-list">
          <option v-for="shift in state?.shifts ?? ['早班', '中班', '晚班']" :key="shift" :value="shift" />
        </datalist>

        <div class="page-actions ho-modal-actions">
          <button class="btn" type="button" data-testid="handover-modal-cancel" @click="closeModal">取消</button>
          <button class="btn primary" type="submit" data-testid="handover-modal-submit" :disabled="busy">
            {{ busy ? '提交中…' : '确认提交' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  applyDeparture as apiApplyDeparture,
  confirmDeparture as apiConfirmDeparture,
  createPickup,
  recoverBox,
  registerBox,
  reassignVoucher,
  resetHandoverScenario,
  submitReceipt,
  verifyReceipt as apiVerifyReceipt,
  witnessDelivery,
  loadHandoverState,
} from '@/api/handover'
import type { HandoverResult, HandoverState, HandoverVoucher, VehicleEligibility } from '@/data/handover'

const props = withDefaults(defineProps<{ embedded?: boolean }>(), { embedded: false })
const emit = defineEmits<{ (event: 'changed'): void }>()

type ModalKind = 'box' | 'pickup' | 'receipt' | 'recover' | 'witness' | 'reassign' | null

const state = ref<HandoverState | null>(null)
const loading = ref(false)
const busy = ref(false)
const errorMessage = ref('')
const noticeMessage = ref('')

const modalKind = ref<ModalKind>(null)
const modalVoucher = ref<HandoverVoucher | null>(null)
const modalError = ref('')
const form = ref<Record<string, unknown>>({})

const transitCount = computed(() => state.value?.vouchers.filter((v) => v.status === '运输中').length ?? 0)
const pendingCount = computed(() => state.value?.vouchers.filter((v) => v.status === '待交接').length ?? 0)
const deliveredCount = computed(() => state.value?.vouchers.filter((v) => v.status === '已签收').length ?? 0)
const abnormalCount = computed(() => state.value?.vouchers.filter((v) => v.abnormal || String(v.回执状态).includes('不符') || String(v.回执状态).includes('驳回')).length ?? 0)
const reversedEvents = computed(() => [...(state.value?.events ?? [])].reverse())

const modalTitle = computed(() => {
  switch (modalKind.value) {
    case 'box': return '礼服出库封箱登记'
    case 'pickup': return modalVoucher.value ? `现场取箱 / 重新交接 · ${modalVoucher.value.封箱号}` : '现场取箱'
    case 'receipt': return `提交 / 恢复封签回执 · ${modalVoucher.value?.封箱号 ?? ''}`
    case 'recover': return `现场收回实箱 · ${modalVoucher.value?.封箱号 ?? ''}`
    case 'witness': return `见证有效签收直接送达 · ${modalVoucher.value?.封箱号 ?? ''}`
    case 'reassign': return `改派登记 · ${modalVoucher.value?.封箱号 ?? ''}`
    default: return ''
  }
})

function eligibilityOf(vehicleId: number): VehicleEligibility | null {
  return state.value?.eligibility.find((item) => item.vehicle_id === vehicleId) ?? null
}

function hasPendingApplication(vehicleId: number): boolean {
  return eligibilityOf(vehicleId)?.application?.state === '待离场核对'
}

function badgeText(vehicleId: number): string {
  const elig = eligibilityOf(vehicleId)
  if (!elig) return '—'
  if (elig.manifest) return '已发车冻结'
  if (elig.eligible) return '凭证齐全·可发车'
  return '无随车凭证'
}

function badgeClass(vehicleId: number): string {
  const elig = eligibilityOf(vehicleId)
  if (elig?.manifest) return 'ho-badge-done'
  if (elig?.eligible) return 'ho-badge-ok'
  return 'ho-badge-none'
}

function receiptClass(voucher: HandoverVoucher): string {
  const text = voucher.回执状态
  if (text.includes('不符') || text.includes('驳回')) return 'ho-text-danger'
  if (text.includes('通过') || text.includes('有效签收')) return 'ho-text-ok'
  if (text.includes('迟到') || text.includes('待核') || text.includes('未到')) return 'ho-text-warn'
  return 'ho-muted'
}

async function reload(): Promise<void> {
  loading.value = true
  errorMessage.value = ''
  try {
    state.value = await loadHandoverState()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '随车交接状态读取失败'
  } finally {
    loading.value = false
  }
}

function flashResult(result: HandoverResult | null): boolean {
  if (result && !result.ok) {
    errorMessage.value = result.message || '交接操作未通过核对'
    return false
  }
  if (result) noticeMessage.value = result.message || '操作完成'
  return true
}

async function runDirect(action: () => Promise<HandoverResult>): Promise<void> {
  busy.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await action()
    if (flashResult(result)) {
      await reload()
      emit('changed')
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  } finally {
    busy.value = false
  }
}

function applyDeparture(vehicleId: number): void {
  void runDirect(() => apiApplyDeparture(vehicleId, { operator: '司机申请' }))
}

function confirmDeparture(vehicleId: number): void {
  void runDirect(() => apiConfirmDeparture(vehicleId, { operator: '婚车调度·陈立' }))
}

function verifyReceipt(voucher: HandoverVoucher): void {
  void runDirect(() => apiVerifyReceipt(voucher.id, { operator: '试穿员·周敏' }))
}

function doReset(): void {
  void runDirect(async () => {
    const result = await resetHandoverScenario()
    return result
  })
}

function openModal(kind: Exclude<ModalKind, null>, voucher?: HandoverVoucher): void {
  modalKind.value = kind
  modalVoucher.value = voucher ?? null
  modalError.value = ''
  errorMessage.value = ''
  const base: Record<string, unknown> = {}
  if (kind === 'box') {
    Object.assign(base, { box_no: '', shift: '早班', dress_code: '', seal_no: '', operator: '试穿员·周敏', note: '' })
  } else if (kind === 'pickup' && voucher) {
    Object.assign(base, {
      shift: voucher.班次 || '早班', box_no: voucher.封箱号,
      handover_person: voucher.交接人 || '试穿员·周敏', driver: voucher.当前司机 || '',
      vehicle_id: voucher.vehicle?.vehicle_id ? String(voucher.vehicle.vehicle_id) : '', note: '',
    })
  } else if (kind === 'receipt' && voucher) {
    Object.assign(base, {
      shift: voucher.班次 || '早班', box_no: voucher.封箱号, signer: voucher.当前司机 || '',
      receipt_no: '', seal_ok: true, late: true,
    })
  } else if (kind === 'recover') {
    Object.assign(base, { operator: '试穿员·周敏', seal_intact: true, note: '' })
  } else if (kind === 'witness' && voucher) {
    Object.assign(base, {
      witness: '试穿员·周敏', shift: voucher.班次 || '早班',
      signer: voucher.当前司机 || '', seal_intact: true, late: true,
    })
  } else if (kind === 'reassign' && voucher) {
    Object.assign(base, {
      vehicle_id: voucher.reassign_target?.vehicle_id ? String(voucher.reassign_target.vehicle_id) : '',
      to_driver: voucher.reassign_target?.driver || '',
      reason: '同一件礼服的改派已到调度，两辆车都在装货区尚未出发',
      operator: '调度·陈立',
    })
  }
  form.value = base
}

function closeModal(): void {
  modalKind.value = null
  modalVoucher.value = null
  modalError.value = ''
}

function onVehicleChange(): void {
  const id = Number(form.value.vehicle_id)
  const vehicle = state.value?.vehicles.find((item) => item.id === id)
  if (!vehicle) return
  if (modalKind.value === 'pickup') form.value.driver = vehicle.司机安排
  if (modalKind.value === 'reassign') form.value.to_driver = vehicle.司机安排
}

async function submitModal(): Promise<void> {
  const kind = modalKind.value
  if (!kind) return
  const voucher = modalVoucher.value
  if (kind !== 'box' && !voucher) return
  busy.value = true
  modalError.value = ''
  errorMessage.value = ''
  try {
    const payload = { ...form.value }
    let result: HandoverResult
    if (kind === 'box') {
      result = await registerBox(payload)
    } else if (kind === 'pickup') {
      result = await createPickup(payload)
    } else if (kind === 'receipt') {
      result = await submitReceipt(payload)
    } else if (kind === 'recover') {
      result = await recoverBox(voucher!.id, payload)
    } else if (kind === 'witness') {
      result = await witnessDelivery(voucher!.id, payload)
    } else {
      result = await reassignVoucher(voucher!.id, payload)
    }
    if (!result.ok) {
      modalError.value = result.message || '操作未通过核对'
      errorMessage.value = result.message || '操作未通过核对'
      return
    }
    noticeMessage.value = result.message || '操作完成'
    closeModal()
    await reload()
    emit('changed')
  } catch (error) {
    const message = error instanceof Error ? error.message : '提交失败'
    modalError.value = message
    errorMessage.value = message
  } finally {
    busy.value = false
  }
}

onMounted(reload)

// embedded 属性目前仅用于版式区分，保留引用避免未使用告警。
void props
</script>

<style scoped>
.handover-console { display: flex; flex-direction: column; gap: 14px; margin: 18px 0 8px; }
.ho-toolbar { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; flex-wrap: wrap; }
.ho-title { margin: 0 0 4px; font-size: 18px; color: var(--brand, #175849); }
.ho-sub { margin: 0; max-width: 860px; color: var(--muted, #50665e); font-size: 13px; line-height: 1.7; }
.ho-tool-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.ho-alert { margin: 0; padding: 10px 14px; border-radius: 8px; font-size: 13px; line-height: 1.6; }
.ho-alert-error { background: #fef3f2; border: 1px solid #fecdca; color: #b42318; }
.ho-alert-ok { background: #ecfdf3; border: 1px solid #abefc6; color: #067647; }
.ho-loading { margin: 0; color: var(--muted, #50665e); font-size: 13px; }
.ho-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 10px; }
.ho-stat { background: #fff; border: 1px solid var(--border, #cfdbd5); border-top: 3px solid #708c70; border-radius: 10px; padding: 10px 14px; }
.ho-stat span { display: block; font-size: 12px; color: var(--muted, #50665e); }
.ho-stat strong { font-size: 22px; font-family: 'IBM Plex Mono', monospace; }
.ho-stat-warn { border-top-color: #b54708; }
.ho-stat-warn strong { color: #b54708; }
.ho-card { background: #fff; border: 1px solid var(--border, #cfdbd5); border-radius: 10px; padding: 14px 16px; }
.ho-card-head { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
.ho-card-head h4 { margin: 0; font-size: 15px; color: #192e27; }
.ho-hint { font-size: 12px; color: var(--muted, #50665e); }
.ho-vehicle-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 12px; }
.ho-vehicle { border: 1px solid var(--border, #cfdbd5); border-radius: 10px; padding: 12px 14px; background: #fbfdfb; display: flex; flex-direction: column; gap: 6px; }
.ho-vehicle[data-eligible='true'] { border-color: #708c70; box-shadow: 0 0 0 1px #708c70 inset; }
.ho-vehicle-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ho-code { font-family: 'IBM Plex Mono', monospace; font-weight: 700; font-size: 13px; }
.ho-driver { font-weight: 700; font-size: 14px; }
.ho-badge { margin-left: auto; font-size: 12px; padding: 2px 10px; border-radius: 999px; white-space: nowrap; }
.ho-badge-ok { background: #dcfae6; color: #067647; }
.ho-badge-none { background: #f2f4f7; color: #667085; }
.ho-badge-done { background: #e6ede7; color: #344e40; }
.ho-vehicle-model { font-size: 13px; }
.ho-vehicle-route { font-size: 12px; color: var(--muted, #50665e); }
.ho-vehicle-boxes { font-size: 13px; line-height: 1.6; }
.ho-manifest-line { font-size: 12px; color: #344e40; background: #e6ede7; border-radius: 6px; padding: 6px 8px; }
.ho-vehicle-actions { display: flex; gap: 8px; margin-top: 4px; }
.ho-vehicle-actions .btn { min-height: 36px; padding: 6px 10px; font-size: 13px; flex: 1; }
.ho-table { font-size: 12.5px; }
.ho-table td { min-width: 0; }
.ho-status-cell { max-width: 320px; line-height: 1.6; color: #334155; }
.ho-nowrap { white-space: nowrap; }
.ho-actions { gap: 4px 10px; }
.ho-link-danger { color: #b42318; }
.ho-muted { color: var(--muted, #50665e); }
.ho-text-danger { color: #b42318; font-weight: 700; }
.ho-text-ok { color: #067647; font-weight: 700; }
.ho-text-warn { color: #b54708; font-weight: 700; }
.ho-grid-2 { display: grid; grid-template-columns: 1.2fr 1fr; gap: 14px; align-items: start; }
.ho-empty { padding: 18px 4px; text-align: center; }
.ho-tag { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; white-space: nowrap; }
.tag-active { background: #dcfae6; color: #067647; }
.tag-closed { background: #fef3f2; color: #b42318; }
.tag-done { background: #e6ede7; color: #344e40; }
.ho-manifest { border: 1px dashed var(--border, #cfdbd5); border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; background: #fafcf9; }
.ho-manifest-head { font-size: 13px; line-height: 1.6; }
.ho-manifest ul { margin: 6px 0 0; padding-left: 18px; font-size: 12.5px; line-height: 1.8; color: #334155; }
.ho-events { list-style: none; margin: 0; padding: 0; max-height: 320px; overflow-y: auto; }
.ho-events li { display: grid; grid-template-columns: 148px 110px 150px 1fr; gap: 8px; padding: 7px 4px; border-bottom: 1px solid #f0f2f5; font-size: 12.5px; line-height: 1.6; }
.ho-events time { color: var(--muted, #50665e); font-family: 'IBM Plex Mono', monospace; }
.ho-event-action { font-weight: 700; color: var(--brand, #175849); white-space: nowrap; }
.ho-event-actor { color: #475467; white-space: nowrap; }
.ho-event-detail { color: #334155; }
.ho-modal { width: min(620px, 100%); }
.ho-modal-tip { background: #f4f8f5; border-left: 3px solid #708c70; padding: 8px 12px; font-size: 12.5px; line-height: 1.7; color: #344e40; border-radius: 0 6px 6px 0; margin: 0 0 12px; }
.ho-check { display: flex; align-items: center; gap: 8px; font-size: 13px; margin: 8px 0 12px; }
.ho-check input { width: 16px; height: 16px; }
.ho-modal-actions { justify-content: flex-end; margin-top: 14px; }
@media (max-width: 900px) {
  .ho-grid-2 { grid-template-columns: 1fr; }
  .ho-events li { grid-template-columns: 1fr; gap: 2px; }
}
</style>
