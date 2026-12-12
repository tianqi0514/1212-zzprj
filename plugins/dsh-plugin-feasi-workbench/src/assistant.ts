import { latest, blockers, calc, digits, type Book } from './domain.ts'
import type { Area } from './shell'
export type Chat = { asks: { q: string; a: string; area: Area; version: number }[] }
export function answer(q: string, b: Book): Chat['asks'][number] {
  const { version, facts } = latest(b),
    now = calc(facts)
  let a = '',
    area: Area = 'deduct'
  if (/资料|来源|依据|任务书/.test(q)) {
    area = 'archive'
    a =
      '项目资料有任务书、规划条件、测算说明与规模比选意见。原任务书采用 36 班，48 班来自比选意见。实际采用的数值请按底账及后续决策核对。'
  } else if (/审|核对|锁|交付|缺|导出/.test(q)) {
    area = 'delivery'
    a = '审阅前还有 ' + blockers(b).length + ' 项提醒。' + blockers(b).join('。') + '。'
  } else if (/写作|报告|正文|章节/.test(q)) {
    area = 'write'
    a =
      '可以从第三章“需求分析与产出方案”开始核对，当前底账是 ' +
      now.classes +
      ' 班、' +
      digits(now.seats) +
      ' 个学位。点击行内数字可查看依据。'
  } else if (/班|学位|试算|投资|建安|单价|面积/.test(q)) {
    const n = Number(q.match(/(\d+)\s*班/)?.[1] ?? facts.classes)
    if (n < 1 || n > 150) a = '合成案例支持试算 1 至 150 班。'
    else {
      const v = calc({ ...facts, classes: n })
      a =
        '按 ' +
        n +
        ' 班、每班 ' +
        v.size +
        ' 人测算，共 ' +
        digits(v.seats) +
        ' 个学位，生均地上面积 ' +
        digits(v.per) +
        ' ㎡。按底账面积和假设单价，地上建安费为 ' +
        digits(v.cost) +
        ' 万元。试算不改变底账。'
    }
  } else a = '当前为离线演示。可以问我“48 班有多少学位”“有哪些资料”或“交付前还缺什么”。'
  return { q, a, area, version }
}
