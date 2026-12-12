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
  fillChapter?: (index: number) => void
  openSource: (ref: number) => void
  exportReview: () => void
  resolveLock?: (index: number) => void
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
      detail: title.includes('缺正文') ? '' : '对照底账核对单位和口径。',
    }
  }
  if (title.includes('学位缺口'))
    return {
      title,
      category: title.startsWith('已补录') ? '专业复核' : '待补资料',
      chapters: [2],
      refs: [1, 4],
      detail: '核对片区适龄人口和现有学位。',
    }
  if (title.includes('教学用房'))
    return {
      title,
      category: title.startsWith('已补录') ? '专业复核' : '待补资料',
      chapters: [4, 8],
      refs: [2],
      detail: '对照平面图核实逐层用途。',
    }
  if (title.includes('估算表'))
    return {
      title,
      category: title.startsWith('已补录') ? '专业复核' : '待补资料',
      chapters: [6],
      refs: [3],
      detail: '地上建安费仅供试算。',
    }
  return {
    title,
    category: '专业复核',
    chapters: [],
    refs: [],
    detail: '',
  }
}

export function Delivery({
  book,
  openChapter,
  fillChapter = openChapter,
  openSource,
  exportReview,
  resolveLock,
}: DeliveryProps) {
  const [filter, setFilter] = useState<Filter>('全部')
  const current = latest(book)
  const items = blockers(book).map((title) => describe(title, book))
  const available = filters.filter((f) => f === '全部' || items.some((i) => i.category === f))
  const active = available.includes(filter) ? filter : '全部'
  const visible = items.filter((item) => active === '全部' || item.category === active)
  const chapters = book.chapters.map((chapter, i) => ({
    i,
    chapter,
    version: pinned(book, i).version,
    count: pending(book, i).length,
  }))
  const mixed = chapters.filter((c) => c.version !== current.version || c.count > 0)
  const resolve = (index: number) =>
    pending(book, index).length && resolveLock ? resolveLock(index) : openChapter(index)
  const locked = chapters.filter((c) => c.chapter.lockedAt !== undefined).length

  return (
    <div className="dlv-root" role="region" aria-label="审校交付">
      <div className="dlv-head">
        <div>
          <h2>{project}</h2>
          <div className="dlv-meta">
            <span className="dlv-tag dlv-blue">示例 · 审阅稿</span>
            <span>底账 v{current.version}</span>
            <span>修订 {book.revision}</span>
          </div>
        </div>
        <button
          type="button"
          className="dlv-export"
          onClick={mixed.length ? () => resolve(mixed[0].i) : exportReview}
          aria-describedby="dlv-export-state"
        >
          {mixed.length ? (
            <>
              <LockKeyhole />
              核对差异
            </>
          ) : (
            <>
              <FileDown />
              导出审阅稿
            </>
          )}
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
              <span>{mixed.length} 章保留旧值，核对后可导出。</span>
            </>
          ) : (
            <>
              <b>版本一致</b>
              <span>{items.length} 项待核内容将附在 Word 审阅稿中。</span>
            </>
          )}
        </div>

        <div className="dlv-caption">
          <h3>待核清单</h3>
          <div className="dlv-filters" role="group" aria-label="按待核类型筛选">
            {available.map((f) => (
              <button key={f} aria-pressed={active === f} onClick={() => setFilter(f)}>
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
                {item.detail && <p>{item.detail}</p>}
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
                    <button
                      key={i}
                      onClick={() =>
                        item.category === '版本差异'
                          ? resolve(i)
                          : item.category === '待补资料'
                            ? fillChapter(i)
                            : openChapter(i)
                      }
                      title={chapterNames[i]}
                    >
                      {item.category === '版本差异' ? '核对第 ' + (i + 1) + ' 章' : '第 ' + (i + 1) + ' 章'}
                      <ChevronRight />
                    </button>
                  ))
                ) : (
                  <span>全书</span>
                )}
              </div>
            </div>
          ))}
        </div>

        <details className="dlv-details">
          <summary>
            章节与版本
            <span>
              共 {chapters.length} 章　人工锁定 {locked} 章
            </span>
          </summary>
          <div className="dlv-versions">
            {chapters.map(({ chapter, i, version, count }) => (
              <button key={i} className="dlv-chapter" onClick={() => resolve(i)}>
                <span className="dlv-number">{String(i + 1).padStart(2, '0')}</span>
                <span className="dlv-name">{chapterNames[i]}</span>
                {count > 0 && <span className="dlv-tag dlv-red">{count} 项差异</span>}
                {chapter.lockedAt !== undefined && <LockKeyhole aria-label="人工锁定" />}
                <span className="dlv-version">底账 v{version}</span>
                <ChevronRight />
              </button>
            ))}
          </div>
        </details>
      </div>
    </div>
  )
}
