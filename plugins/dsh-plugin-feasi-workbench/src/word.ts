import {
  Document,
  Packer,
  Paragraph,
  TextRun,
  HeadingLevel,
  Table,
  TableRow,
  TableCell,
  WidthType,
  Footer,
  PageNumber,
} from 'docx'
import {
  type Book,
  latest,
  blockers,
  tables,
  info,
  pending,
  pinned,
  digits,
  project,
  chapterNames,
  plain,
  calc,
  clauses,
  valueBasis,
} from './domain.ts'
export async function reviewDoc(b: Book) {
  if (b.chapters.some((_, i) => pinned(b, i).version !== latest(b).version)) throw Error('禁止混版导出')
  const title = (text: string) =>
    new Paragraph({ text, heading: HeadingLevel.HEADING_1, spacing: { before: 320, after: 180 } })
  const body = (text: string) => new Paragraph({ text, spacing: { line: 380, after: 150 } })
  const row = (texts: string[], header = false) =>
    new TableRow({
      children: texts.map(
        (t) =>
          new TableCell({
            shading: { fill: header ? 'E7F1EF' : 'FFFFFF' },
            children: [
              new Paragraph({
                children: [new TextRun({ text: t, bold: header })],
                spacing: { before: 100, after: 100 },
              }),
            ],
          }),
      ),
    })
  const children: (Paragraph | Table)[] = [
    new Paragraph({ text: project, heading: HeadingLevel.TITLE }),
    title('可行性研究报告 · 审阅稿'),
    body(
      '合成案例 · 底账 v' + latest(b).version + ' · 编辑修订 ' + b.revision + ' · 仅用于交互测试，不得报批',
    ),
    title('审阅前请核对'),
    ...blockers(b).map((s) => body('• ' + s)),
  ]
  b.chapters.forEach((c, i) => {
    const snap = pinned(b, i),
      values = calc(snap.facts)
    children.push(
      title('第 ' + (i + 1) + ' 章　' + chapterNames[i]),
      body('取值版本 v' + snap.version + (pending(b, i).length ? '　人工锁定，待确认变更' : '')),
    )
    for (const n of c.body.content ?? []) {
      if (n.type === 'heading') {
        children.push(new Paragraph({ heading: HeadingLevel.HEADING_2, text: plain(n, snap.facts) }))
        continue
      }
      children.push(
        new Paragraph({
          spacing: { line: 380, after: 150 },
          children: (n.content ?? []).map(
            (t) =>
              new TextRun({
                text: plain(t, snap.facts),
                bold: t.marks?.some((m) => m.type === 'bold'),
                italics: t.marks?.some((m) => m.type === 'italic'),
                break: t.type === 'hardBreak' ? 1 : 0,
              }),
          ),
        }),
      )
    }
    if (tables[i + 1])
      children.push(
        new Table({
          width: { size: 100, type: WidthType.PERCENTAGE },
          rows: [
            row(['指标', '取值', '单位', '来源或算式'], true),
            ...tables[i + 1].map((k) =>
              row([info[k][0], digits(values[k]), info[k][1], valueBasis(b, snap.version, k)]),
            ),
          ],
        }),
      )
  })
  children.push(
    title('附录　示例资料与决策记录'),
    ...clauses.map(([t, p, s], i) => body('〔' + (i + 1) + '〕' + t + ' · ' + p + '　' + s)),
    ...b.chapters.flatMap((c, i) =>
      (c.decisions ?? []).map((d) =>
        body(
          '第 ' +
            (i + 1) +
            ' 章 · v' +
            d.version +
            '　保留意见　' +
            d.sentence.replaceAll('\ufffc', '〔绑定值〕') +
            '　依据　' +
            d.reason,
        ),
      ),
    ),
    ...b.entries.map((e) =>
      body(
        'v' +
          e.version +
          '　' +
          e.note +
          '　' +
          Object.entries(e.facts)
            .map(([k, v]) => info[k as keyof typeof e.facts][0] + ' ' + v)
            .join('，'),
      ),
    ),
  )
  const doc = new Document({
    creator: '推演写作 2.0',
    sections: [
      {
        footers: {
          default: new Footer({
            children: [
              new Paragraph({
                children: [
                  new TextRun('审阅稿　·　合成数据　｜　'),
                  new TextRun({ children: [PageNumber.CURRENT] }),
                ],
              }),
            ],
          }),
        },
        children,
      },
    ],
  })
  return Packer.toBlob(doc)
}

export function requestDoc(
  book: Book,
  needs: ReadonlyArray<{ i: number; name: string; request: string; owner: string }>,
) {
  const paragraphs = [
    new Paragraph({ text: '客户提资单 · 合成示例', heading: HeadingLevel.TITLE }),
    new Paragraph({
      text: project + '　底账 v' + latest(book).version + '　请注明文件版次、出具日期与具体页码。',
    }),
  ]
  for (const need of needs) {
    const record = book.chapters[need.i].supplement
    paragraphs.push(
      new Paragraph({ text: '第 ' + (need.i + 1) + ' 章　' + need.name, heading: HeadingLevel.HEADING_1 }),
      new Paragraph({ text: '责任方　' + need.owner }),
      new Paragraph({
        text: record ? '已补录 ' + record.evidence + '，请复核并补齐证明。' : '待提供　' + need.request,
      }),
    )
  }
  return Packer.toBlob(new Document({ creator: '推演写作', sections: [{ children: paragraphs }] }))
}
