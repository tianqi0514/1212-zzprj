import { useState } from 'react'
import { ArrowUpRight, ChevronRight, FileDown, LockKeyhole } from 'lucide-react'
import {
  type Book,
  blockers,
  calc,
  chapterNames,
  clauses,
  fmt,
  info,
  latest,
  pending,
  pinned,
  project,
} from './domain.ts'
import './delivery.css'

type DeliveryProps = {
  book: Book
  openChapter: (index: number) => void
  openSource: (ref: number) => void
  exportReview: () => void
}

const filters = ['全部', '待补资料', '正文核对', '版本差异', '专业复核'] as const
type Filter = (typeof filters)[number]
type Item = {
  title: string
  category: Exclude<Filter, '全部'>
  detail: string
  chapters: number[]
  refs: number[]
}

// Share the exact list printed by reviewDoc. Enrichment is for navigation only.
function describe(title: string, book: Book): Item {
  const chapter = /^第 (\d+) 章/.exec(title)
  if (chapter) {
    const index = Number(chapter[1]) - 1
    if (title.includes('锁定数据')) {
      const before = calc(pinned(book, index).facts)
      const after = calc(latest(book).facts)
      const detail = pending(book, index)
        .map((k) => info[k][0] + ' ' + fmt(before[k], k) + ' → ' + fmt(after[k], k))
        .join('，')
      return { title, category: '版本差异', detail, chapters: [index], refs: [] }
    }
    return {
      title,
      category: '正文核对',
      chapters: [index],
      refs: [],
      detail: title.includes('缺正文') ? '补充本章正文后再检查。' : '对照底账检查数字、单位与适用范围。',
    }
  }
  if (title.includes('学位缺口'))
    return {
      title,
      category: '待补资料',
      chapters: [2],
      refs: [1, 4],
      detail: '核实服务范围内适龄人口、现有学位和本项目承担规模。',
    }
  if (title.includes('教学用房'))
    return {
      title,
      category: '待补资料',
      chapters: [4, 8],
      refs: [2],
      detail: '向设计方补取各层平面图，区分建筑总层数与教学用房所在层。',
    }
  if (title.includes('估算表'))
    return {
      title,
      category: '待补资料',
      chapters: [6],
      refs: [3],
      detail: '地上建安费仅为试算，需复核单价、费用范围和资金安排。',
    }
  return {
    title,
    category: '专业复核',
    chapters: [],
    refs: [],
    detail: '当前文件用于征求意见，不得作为正式报批件。',
  }
}

export function Delivery({ book, openChapter, openSource, exportReview }: DeliveryProps) {
  const [filter, setFilter] = useState<Filter>('全部')
  const current = latest(book)
  const items = blockers(book).map((title) => describe(title, book))
  const visible = items.filter((item) => filter === '全部' || item.category === filter)
  const chapters = book.chapters.map((chapter, i) => ({
    i,
    chapter,
    version: pinned(book, i).version,
    count: pending(book, i).length,
  }))
  const mixed = chapters.filter((c) => c.version !== current.version || c.count > 0)
  const locked = chapters.filter((c) => c.chapter.lockedAt !== undefined).length

  return (
    <div className="dlv-root" role="region" aria-label="审校交付">
      <div className="dlv-head">
        <div>
          <h2>{project}</h2>
          <div className="dlv-meta">
            <span className="dlv-tag dlv-blue">审阅稿</span>
            <span>底账 v{current.version}</span>
            <span>编辑修订 {book.revision}</span>
          </div>
        </div>
        <button
          type="button"
          className="dlv-export"
          disabled={mixed.length > 0}
          onClick={exportReview}
          aria-describedby="dlv-export-state"
        >
          <FileDown />
          导出审阅稿
        </button>
      </div>
      <div className="dlv-body">
        <div
          id="dlv-export-state"
          role="status"
          className={'dlv-notice' + (mixed.length ? ' dlv-conflict' : '')}
        >
          {mixed.length ? (
            <>
              <b>导出受限</b>
              <span>{mixed.length} 章仍沿用旧底账，请先核对锁定内容。</span>
              <button onClick={() => openChapter(mixed[0].i)}>
                查看第 {mixed[0].i + 1} 章<ChevronRight />
              </button>
            </>
          ) : (
            <>
              <b>版本一致</b>
              <span>
                全书 {chapters.length} 章采用底账 v{current.version}，{items.length} 项待核内容将随 Word
                审阅稿导出。
              </span>
            </>
          )}
        </div>

        <div className="dlv-caption">
          <h3>待核清单</h3>
          <div className="dlv-filters" role="group" aria-label="按待核类型筛选">
            {filters.map((f) => (
              <button key={f} aria-pressed={filter === f} onClick={() => setFilter(f)}>
                {f}
                <span>{f === '全部' ? items.length : items.filter((i) => i.category === f).length}</span>
              </button>
            ))}
          </div>
        </div>
        <div className="dlv-list">
          <div className="dlv-row dlv-legend">
            <span>类型</span>
            <span>核对事项</span>
            <span>相关资料</span>
            <span>定位章节</span>
          </div>
          {visible.map((item) => (
            <div key={item.title} className="dlv-row">
              <span
                className={
                  'dlv-tag ' +
                  (item.category === '版本差异' ? 'dlv-red' : item.category === '专业复核' ? '' : 'dlv-gold')
                }
              >
                {item.category}
              </span>
              <div className="dlv-issue">
                <strong>{item.title}</strong>
                <p>{item.detail}</p>
              </div>
              <div className="dlv-links">
                {item.refs.length ? (
                  item.refs.map((ref) => (
                    <button key={ref} onClick={() => openSource(ref)} title={clauses[ref - 1][1]}>
                      {clauses[ref - 1][0]}
                      <ArrowUpRight />
                    </button>
                  ))
                ) : (
                  <span>—</span>
                )}
              </div>
              <div className="dlv-links">
                {item.chapters.length ? (
                  item.chapters.map((i) => (
                    <button key={i} onClick={() => openChapter(i)} title={chapterNames[i]}>
                      第 {i + 1} 章<ChevronRight />
                    </button>
                  ))
                ) : (
                  <span>全书</span>
                )}
              </div>
            </div>
          ))}
          {!visible.length && (
            <div className="dlv-empty" role="status">
              暂无{filter}事项
              <button onClick={() => setFilter('全部')}>查看全部</button>
            </div>
          )}
        </div>

        <div className="dlv-caption">
          <h3>章节与版本</h3>
          <span>
            共 {chapters.length} 章　人工锁定 {locked} 章
          </span>
        </div>
        <div className="dlv-versions">
          {chapters.map(({ chapter, i, version, count }) => (
            <button key={i} className="dlv-chapter" onClick={() => openChapter(i)}>
              <span className="dlv-number">{String(i + 1).padStart(2, '0')}</span>
              <span className="dlv-name">{chapterNames[i]}</span>
              {count > 0 && <span className="dlv-tag dlv-red">{count} 项差异</span>}
              {chapter.lockedAt !== undefined && <LockKeyhole aria-label="人工锁定" />}
              <span className="dlv-version">底账 v{version}</span>
              <ChevronRight />
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
