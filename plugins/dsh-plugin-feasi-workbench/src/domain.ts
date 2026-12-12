import type { JSONContent } from '@tiptap/core'
export const project = '青禾实验中学新建工程'
export const storageKey = 'feasi-synthetic-2.0.1'
export const chapterNames = [
  '项目概述',
  '项目背景与建设必要性',
  '需求分析与产出方案',
  '项目选址与要素保障',
  '项目建设方案',
  '项目运营方案',
  '投融资与财务方案',
  '项目影响效果分析',
  '项目风险管控方案',
  '研究结论与建议',
]
export const initial = { classes: 36, size: 50, area: 28000, land: 32000, price: 5500 }
export type Input = typeof initial
export type Key = keyof Input
export const limits: Record<Key, [number, number]> = {
  classes: [1, 150],
  size: [1, 100],
  area: [1, 500000],
  land: [1, 999999],
  price: [1, 99999],
}
export const inputs = Object.keys(initial) as Key[]
export function calc(x: Input) {
  for (const k of inputs) {
    const [min, max] = limits[k]
    if (!Number.isSafeInteger(x[k]) || x[k] < min || x[k] > max) throw new Error('请填写范围内的整数')
  }
  const seats = x.classes * x.size
  return {
    ...x,
    seats,
    // All operands are positive integers. Round once after scaling to cents.
    per: Math.round((x.area * 100) / seats) / 100,
    cost: Math.round((x.area * x.price) / 100) / 100,
  }
}
export type Metric = keyof ReturnType<typeof calc>
export const info: Record<Metric, [string, string, string]> = {
  classes: ['办学规模', '班', '项目任务书 · 第 2 节'],
  size: ['每班人数', '人', '项目任务书 · 第 2 节'],
  area: ['地上建筑面积', '㎡', '规划条件 · 第 3 节'],
  land: ['总用地面积', '㎡', '规划条件 · 第 2 节'],
  price: ['建安单价假设', '元/㎡', '测算说明 · 示例假设'],
  seats: ['学位规模', '个', '办学规模 × 每班人数'],
  per: ['生均地上面积', '㎡/生', '地上建筑面积 ÷ 学位规模'],
  cost: ['地上建安费试算', '万元', '地上建筑面积 × 单价假设 ÷ 10,000'],
}
export const metrics = Object.keys(info) as Metric[]
export const digits = (v: number) => v.toLocaleString('zh-CN', { maximumFractionDigits: 2 })
export const fmt = (v: number, k: Metric) => digits(v) + ' ' + info[k][1]
export const dependencies: Record<Metric, Key[]> = {
  classes: ['classes'],
  size: ['size'],
  area: ['area'],
  land: ['land'],
  price: ['price'],
  seats: ['classes', 'size'],
  per: ['classes', 'size', 'area'],
  cost: ['area', 'price'],
}
export const clauses = [
  [
    '项目任务书',
    '第 2 节 · 建设规模',
    '原任务书采用 36 班，每班按 50 人测算。另有 48 班比选意见，采用不同规模需记录决策。',
  ],
  [
    '规划条件',
    '第 2–3 节 · 用地与建筑',
    '本次方案的总用地面积为 32,000 ㎡，地上建筑面积暂按 28,000 ㎡。规划上限与方案值分开复核。',
  ],
  [
    '测算说明',
    '表 1 · 地上工程',
    '单价 5,500 元/㎡ 仅作情景假设。地下工程、设备、其他费用和预备费未计入，不能据此确定总投资。',
  ],
  [
    '规模比选意见',
    '方案 B · 待确认',
    '建议将办学规模调整至 48 班，班额仍按每班 50 人试算。先验证空间与费用影响，再确认是否采纳。',
  ],
]
const chapterText = [
  [
    '建设内容与主要指标',
    '学校拟按 [classes] 组织教学，预计可提供 [seats] 学位。建设用地为 [land]，地上建筑面积为 [area]。@1',
    '本稿用于校核规模、建设条件和费用假设。请将需要补充的资料随审阅意见一并反馈。',
  ],
  [
    '教育资源配置',
    '项目拟改善片区教育设施供给。请补充服务范围、常住人口结构与现有学校可供学位资料。',
    '在取得统计依据前，暂不判断区域学位短缺程度。',
  ],
  [
    '办学规模与学位供给',
    '根据项目任务书及后续规模决策，本项目拟按 [classes] 办学。按每班 [size] 测算，可提供 [seats] 学位。@1',
    '本次方案地上建筑面积为 [area]，按满班学位数折算，生均地上建筑面积为 [per]。@2',
    '以上指标用于比较方案。片区适龄人口及现有学位供给尚待核实，本次承担规模需结合区域缺口进一步论证。',
  ],
  [
    '用地条件',
    '项目总用地面积为 [land]，本期方案地上建筑面积为 [area]。@2',
    '需对照规划条件原件确认用地边界、建筑限高和计容范围。',
  ],
  [
    '总平面与建筑设计',
    '本项目按 [classes] 组织教学空间，地上建筑面积暂按 [area]，生均地上面积为 [per]。@2',
    '教学区与运动区的布置应结合用地及交通条件进一步核对。建筑总层数与主要教学用房最高所在层须分别提资。',
  ],
  [
    '运营组织与资源配置',
    '按 [seats] 学位测算运营容量，具体运行人数仍需结合招生节奏及分期启用方案确定。',
    '请补充人员编制、经费来源和维护管理安排。',
  ],
  [
    '工程费用与投资口径',
    '本次仅按地上建筑面积 [area] 和单价假设 [price] 进行情景测算，地上建安费约为 [cost]。@3',
    '上述试算未涵盖地下工程与其他费用。资金来源、正式单价及完整投资估算表待确认。',
  ],
  [
    '资源与环境影响',
    '影响分析应分别确认建筑面积、用能范围和实际使用时段。',
    '在取得专项测算前，保留能耗与碳排放结论。',
  ],
  [
    '风险识别与应对',
    '当前需重点核对生源预测、规划条件及资金落实情况。',
    '请明确风险责任主体、处理时限与应对措施。',
  ],
  [
    '主要研究结论',
    '现阶段方案为 [classes]，对应 [seats] 学位。方案指标与未经确认的条件需分别列示。',
    '本阶段仅供讨论。请在提资、专业复核与投资估算完成后形成最终结论。',
  ],
]
export const tables: Record<number, Metric[]> = {
  1: ['classes', 'seats', 'land', 'area'],
  3: ['classes', 'size', 'seats', 'area', 'per'],
  4: ['land', 'area'],
  5: ['classes', 'area', 'per'],
  7: ['area', 'price', 'cost'],
}
function paragraph(s: string): JSONContent {
  return {
    type: 'paragraph',
    content: s
      .split(/(\[\w+\]|@\d)/)
      .filter(Boolean)
      .map((x) =>
        x.startsWith('[')
          ? { type: 'metric', attrs: { field: x.slice(1, -1) } }
          : x.startsWith('@')
            ? { type: 'source', attrs: { ref: Number(x.slice(1)) } }
            : { type: 'text', text: x },
      ),
  }
}
export type Supplement = { text: string; evidence: string; ledger: number }
export type Chapter = { body: JSONContent; revision: number; lockedAt?: number; supplement?: Supplement }
export type Entry = { version: number; facts: Input; note: string }
export type Book = { entries: Entry[]; chapters: Chapter[]; revision: number }
export const seed = (): Book => ({
  revision: 1,
  entries: [{ version: 1, facts: { ...initial }, note: '任务书与规划条件 · 合成案例' }],
  chapters: chapterText.map(([head, ...paras], i) => ({
    revision: 1,
    body: {
      type: 'doc',
      content: [
        {
          type: 'heading',
          attrs: { level: 2 },
          content: [{ type: 'text', text: (i === 4 ? '5.2' : i + 1 + '.1') + '　' + head }],
        },
        ...paras.map(paragraph),
      ],
    },
  })),
})
export const latest = (b: Book) => b.entries[b.entries.length - 1]
export function pinned(b: Book, i: number): Entry {
  return b.entries.find((e) => e.version === b.chapters[i].lockedAt) ?? latest(b)
}
export function metricsFor(b: Book, i: number) {
  const result = new Set<Metric>(tables[i + 1] ?? [])
  function visit(node: JSONContent) {
    if (node.type === 'metric') result.add(node.attrs!.field)
    node.content?.forEach(visit)
  }
  visit(b.chapters[i].body)
  return [...result]
}
export const differences = (a: Input, b: Input) => {
  const x = calc(a),
    y = calc(b)
  return metrics.filter((k) => x[k] !== y[k])
}
export function affected(b: Book, x: Input) {
  const diff = differences(latest(b).facts, x)
  return b.chapters.flatMap((_, i) => (metricsFor(b, i).some((k) => diff.includes(k)) ? [i] : []))
}
export function pending(b: Book, i: number) {
  return differences(pinned(b, i).facts, latest(b).facts).filter((k) => metricsFor(b, i).includes(k))
}
export function publish(b: Book, expected: number, x: Input, reason: string): Book {
  if (expected !== b.revision) throw Error('预览已过期，请重新核对')
  if (!reason.trim() || !differences(latest(b).facts, x).length) throw Error('请提交有效的变更和依据')
  return {
    ...b,
    revision: b.revision + 1,
    chapters: b.chapters.map((c, i) => {
      if (!c.lockedAt) return c
      const diff = differences(pinned(b, i).facts, x)
      return metricsFor(b, i).some((k) => diff.includes(k)) ? c : { ...c, lockedAt: latest(b).version + 1 }
    }),
    entries: [...b.entries, { facts: { ...x }, note: reason.trim(), version: latest(b).version + 1 }],
  }
}
export function update(
  b: Book,
  i: number,
  revision: number,
  action: 'edit' | 'lock' | 'unlock' | 'accept',
  body?: JSONContent,
): Book {
  const c = b.chapters[i]
  if (revision !== b.revision) throw Error('正文或底账已变更，请重新预览')
  if (action === 'edit' && (c.lockedAt || !body)) throw Error('请先解除本节锁定')
  if (action === 'unlock' && pending(b, i).length) throw Error('请先核对锁定稿中的变更')
  if (action === 'accept' && !pending(b, i).length) throw Error('建议已失效')
  const next = {
    ...c,
    revision: c.revision + 1,
    body: action === 'edit' ? body! : c.body,
    lockedAt: action === 'unlock' || action === 'edit' ? undefined : latest(b).version,
  }
  if (
    action === 'edit' &&
    next.supplement &&
    !plain(next.body, latest(b).facts).includes(next.supplement.text)
  ) {
    delete next.supplement
  }
  return { ...b, revision: b.revision + 1, chapters: b.chapters.map((a, n) => (i === n ? next : a)) }
}
export function plain(node: JSONContent, x: Input): string {
  if (node.type === 'metric') {
    const k = node.attrs!.field as Metric
    return fmt(calc(x)[k], k)
  }
  if (node.type === 'source') return '〔' + node.attrs!.ref + '〕'
  return node.text ?? (node.content ?? []).map((n) => plain(n, x)).join(node.type === 'doc' ? '\n' : '')
}
export function blockers(b: Book) {
  const warnings = [
    b.chapters[2].supplement ? '已补录需求材料，尚需核实区域学位缺口' : '尚需核实区域学位缺口',
    b.chapters[4].supplement ? '已补录主要教学用房最高所在层，待核层位与依据' : '待补主要教学用房最高所在层',
    b.chapters[6].supplement
      ? '已补录测算说明，待核正式估算表与资金来源证明'
      : '缺少正式估算表与资金来源证明',
    '演示项目未接入专业审核，仅供审阅',
  ]
  b.chapters.forEach((c, i) => {
    // This preview only flags literal quantities for review. It never rewrites manual claims.
    // Ignore only the one verbatim, sourced floor paragraph already queued for professional review.
    // Changed text, pasted duplicates and unrelated quantities still need a separate check.
    const floor =
      i === 4 && c.supplement?.evidence.trim() && c.supplement.ledger === latest(b).version
        ? c.supplement.text
        : ''
    let matched = false
    const raw = (c.body.content ?? [])
      .filter((n) => n.type === 'paragraph' || n.type === 'heading')
      .map((n) => (n.content ?? []).map((part) => (part.type === 'text' ? part.text : ' ')).join(''))
      .filter((line) => {
        if (!matched && floor && line === floor) {
          matched = true
          return false
        }
        return true
      })
      .join('\n')
    if (
      /[0-9０-９一二三四五六七八九十百千万零两〇][0-9０-９,.，．一二三四五六七八九十百千万零两〇]*\s*(?:班|人|个|名|学位|㎡|m²|m2|平方米|万?元|层|亩|%|％)/iu.test(
        raw,
      )
    )
      warnings.unshift('第 ' + (i + 1) + ' 章有未绑定的手写数值，变更后请人工核对')
    if (pending(b, i).length) warnings.unshift('第 ' + (i + 1) + ' 章有待合并的锁定数据')
    if (!c.body.content?.some((n) => n.type === 'paragraph' && plain(n, pinned(b, i).facts).trim()))
      warnings.unshift('第 ' + (i + 1) + ' 章缺正文')
  })
  return warnings
}

export function fieldOrigin(b: Book, version: number, key: Key) {
  for (let i = version - 1; i > 0; i--) {
    if (b.entries[i].facts[key] !== b.entries[i - 1].facts[key]) return b.entries[i]
  }
  return b.entries[0]
}

export function valueBasis(b: Book, version: number, key: Metric) {
  if (inputs.includes(key as Key)) {
    const origin = fieldOrigin(b, version, key as Key)
    if (origin.version > 1) return '底账 v' + origin.version + ' · 决策记录'
  }
  return info[key][2]
}
