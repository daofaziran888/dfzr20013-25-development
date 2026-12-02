# 婚庆策划执行平台

策划师、新人、供应商三方协作完成婚礼方案的提案设计、预算审核、流程编排和现场执行调度，确保每个环节按时落地。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 婚礼方案 | `proposal` | 方案书 | 婚礼主题、场地类型、宾客规模 |
| 场地面审 | `venue` | 场地记录 | 场地名称、可用档期、容纳人数 |
| 供应商报价 | `vendor_quote` | 报价单 | 供应商名称、服务品类、单价明细 |
| 流程彩排 | `runway` | 彩排记录 | 彩排日期、参与人员、环节时长 |
| 费用管控 | `cost_control` | 支出记录 | 费用项目、预算额度、实际支出 |
| 宾客名册 | `guest_list` | 宾客信息 | 宾客姓名、关系分类、席位安排 |
| 仪式流程 | `ceremony_flow` | 流程环节 | 环节名称、预定时间、负责人选 |
| 餐饮桌次 | `catering` | 宴席方案 | 菜单套餐、桌数安排、忌口清单 |
| 布置工程 | `decoration` | 布置方案 | 设计效果、材料清单、搭建日期 |
| 礼服试穿 | `dress_fitting` | 试穿记录 | 礼服款式、尺码修改、试穿日期 |
| 随车交接 | `dress_handover` | 随车交接凭证 | 封箱号、班次、交接人、当前司机/车辆、回执与发车清单 |
| 妆发造型 | `makeup` | 造型方案 | 化妆师、发型设计、试妆日期 |
| 摄影录像 | `photo_video` | 拍摄计划 | 摄影师、拍摄清单、取景地点 |
| 演出节目 | `entertainment` | 节目单 | 节目类型、表演时长、演员名单 |
| 婚车调度 | `transport` | 车辆安排 | 车辆型号、司机安排、接送路线 |
| 应急预案 | `emergency` | 应急方案 | 风险场景、备选方案、联系人 |
| 排期统筹 | `rehearsal_schedule` | 时间节点 | 任务名称、开始时间、截止时间 |
| 合同管理 | `contract` | 服务合同 | 签约方、服务内容、合同金额 |
| 善后收尾 | `post_wedding` | 收尾记录 | 归还事项、结算金额、完成日期 |

## 礼服随车交接（跨礼服试穿 / 婚车调度）

礼服出库封箱件通过「礼服随车交接凭证」交给婚车司机运输并核对签收，领域逻辑在
`backend/app/services/handover.py`，专用接口在 `backend/app/routers/handover.py`，
前端专项工作台为 `frontend/src/views/HandoverView.vue`（路由 `/dress_handover`，
侧边栏「随车交接」），并以同步面板嵌入礼服试穿（`/dress_fitting`）和婚车调度
（`/transport`）页面。三个页面读取同一份后端状态，刷新后箱号、司机与实际载运一致。

核心业务规则：

- 现场取箱必须提供 **班次、封箱号、交接人**（并指定司机/车辆）；缺项拒绝登记。
- 同一封箱号只能有一个有效运输人：已有有效领箱关系时，不能再交给第二辆车；
  试穿员现场核实封签后可「收回实箱」，原领箱记录置为 `已收回` 并保留，箱子变为未交箱后可重新取箱。
- 封签回执按 **班次 + 封箱号 + 签收人** 与当前有效领箱记录核对；另一班次的回执不能确认 7 号箱。
- 试穿员可见证司机持有效签收直接送达（`见证送达`），该司机即唯一有效运输人。
- 改派只登记诉求、不覆盖实际拿箱人；车辆申请发车时由凭证闸门核对资格，
  无有效随车凭证的车辆（如装货区等待的第二辆车）申请发车会被驳回。
- 离场核对通过后生成冻结的发车封箱清单（`manifest`），保存原车辆、司机与箱号；
  已发车箱件禁止再改派/取箱，事后改派不能把正运输的一件从历史凭证抹掉。
- `POST /api/handover/reset` 可恢复内置演练场景：7 号箱（早班）已由试穿员周敏
  交给 TRAN-0004 司机甲后离线、迟到回执未回，改派已到调度，TRAN-0004/TRAN-0005
  两车在装货区待发；另有 8 号箱已封箱未取件用于区分状态。

主要接口（业务校验失败统一返回 HTTP 200 + `{ ok: false, message }`）：

```text
GET  /api/handover/state                         凭证/车辆/领箱记录/事件/资格核对快照
GET  /api/handover/eligibility                   每辆车的发车资格与冻结清单
GET  /api/handover/records                       领箱记录、事件流水、发车清单
POST /api/handover/boxes                         封箱出库登记
POST /api/handover/pickups                       现场取箱（班次/封箱号/交接人/司机/车辆）
POST /api/handover/receipts                      提交或恢复封签回执（班次核对）
POST /api/handover/vouchers/{id}/verify-receipt  核对回执
POST /api/handover/vouchers/{id}/recover         现场收回实箱
POST /api/handover/vouchers/{id}/witness-delivery 见证有效签收直接送达
POST /api/handover/vouchers/{id}/reassign        改派登记（不改变当前保管人）
POST /api/handover/vehicles/{id}/apply-departure  司机申请发车（凭证闸门）
POST /api/handover/vehicles/{id}/confirm-departure 离场核对并冻结清单发车
POST /api/handover/reset                         恢复演练场景
```

同样的动作也可走通用动作入口：`POST /api/dress_handover/{id}/actions`
（body `{ "action": "现场取箱", "values": { "班次": "...", "封箱号": "7号箱", ... } }`，
参数也支持平铺在请求体上）；`POST /api/transport/{车辆id}/actions` 的
`申请发车` / `核对发车` 与 `POST /api/dress_fitting/{试穿id}/actions` 的交接类动作
都会委托到同一套领域规则，并把 `随车箱号 / 交接司机 / 交接状态` 同步回两个模块记录。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
