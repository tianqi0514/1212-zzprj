import { Extension, Node, type Editor } from '@tiptap/core'
import type { Command } from '@tiptap/pm/state'
import {
  addRowAfter,
  addColumnAfter,
  deleteColumn,
  deleteRow,
  deleteTable,
  goToNextCell,
  mergeCells,
  splitCell,
  tableEditing,
  findTable,
} from '@tiptap/pm/tables'
import { Table2, List, ListOrdered } from 'lucide-react'

const id = (key: string, attr: string) => ({
  default: null,
  parseHTML: () => null,
  renderHTML: (attrs: Record<string, string>) => ({ [attr]: attrs[key] }),
})

// Bind the table roles used by the ProseMirror editing plugin already shipped with Tiptap.
const roles: Record<string, string> = {
  table: 'table',
  tableRow: 'row',
  tableCell: 'cell',
  tableHeader: 'header_cell',
}
const Tables = Extension.create({
  name: 'reportTables',
  extendNodeSchema(node) {
    return roles[node.name] ? { tableRole: roles[node.name] } : {}
  },
  addProseMirrorPlugins: () => [tableEditing()],
  addKeyboardShortcuts() {
    return {
      Tab: () => goToNextCell(1)(this.editor.state, this.editor.view.dispatch),
      'Shift-Tab': () => goToNextCell(-1)(this.editor.state, this.editor.view.dispatch),
    }
  },
})

const Table = Node.create({
  name: 'table',
  group: 'block',
  content: 'tableRow+',
  isolating: true,
  addAttributes: () => ({
    caption: {
      default: null,
      renderHTML: () => ({}),
      parseHTML: (e) => e.querySelector('caption')?.textContent?.trim().slice(0, 500) || null,
    },
  }),
  parseHTML: () => [{ tag: 'table' }],
  renderHTML: ({ node, HTMLAttributes }) => [
    'div',
    { class: 'lr-grid', ...HTMLAttributes },
    ['table', {}, ...(node.attrs.caption ? [['caption', {}, node.attrs.caption]] : []), ['tbody', {}, 0]],
  ],
})
const Row = Node.create({
  name: 'tableRow',
  content: '(tableCell | tableHeader)*',
  addAttributes: () => ({ rowId: id('rowId', 'data-row-id') }),
  parseHTML: () => [{ tag: 'tr' }],
  renderHTML: ({ HTMLAttributes }) => ['tr', HTMLAttributes, 0],
})

function cell(name: string, tag: string) {
  const span = (key: string) => ({
    default: 1,
    parseHTML: (e: HTMLElement) => Math.max(1, Math.min(32, parseInt(e.getAttribute(key) || '1', 10) || 1)),
  })
  return Node.create({
    name,
    content: 'paragraph+',
    isolating: true,
    addAttributes: () => ({
      cellId: id('cellId', 'data-cell-id'),
      colspan: span('colspan'),
      rowspan: span('rowspan'),
      colwidth: { default: null, parseHTML: () => null, renderHTML: () => ({}) },
    }),
    parseHTML: () => [{ tag }],
    renderHTML: ({ HTMLAttributes }) => [tag, HTMLAttributes, 0],
  })
}

// Keep the live schema aligned with the server: flat lists of one or more paragraphs.
const Item = Node.create({
  name: 'listItem',
  content: 'paragraph+',
  defining: true,
  parseHTML: () => [{ tag: 'li' }],
  renderHTML: () => ['li', 0],
  addKeyboardShortcuts() {
    return { Enter: () => this.editor.commands.splitListItem(this.name) }
  },
})

export const richStructure = [Tables, Table, Row, cell('tableHeader', 'th'), cell('tableCell', 'td'), Item]

export function insertGrid(editor: Editor, caption: string, rows: number, cols: number) {
  const content = Array.from({ length: rows }, (_, r) => ({
    type: 'tableRow',
    content: Array.from({ length: cols }, () => ({
      type: r ? 'tableCell' : 'tableHeader',
      content: [{ type: 'paragraph' }],
    })),
  }))
  return editor.chain().focus().insertContent({ type: 'table', attrs: { caption }, content }).run()
}

const changes: [string, Command][] = [
  ['加行', addRowAfter],
  ['加列', addColumnAfter],
  ['合并', mergeCells],
  ['拆分', splitCell],
  ['删行', deleteRow],
  ['删列', deleteColumn],
  ['删除表格', deleteTable],
]
export function ListActions({ editor }: { editor: Editor }) {
  const disabled = editor.isActive('table')
  return (
    <>
      <button
        title="项目符号"
        aria-pressed={editor.isActive('bulletList')}
        disabled={disabled}
        onClick={() => editor.chain().focus().toggleBulletList().run()}
      >
        <List />
      </button>
      <button
        title="编号列表"
        aria-pressed={editor.isActive('orderedList')}
        disabled={disabled}
        onClick={() => editor.chain().focus().toggleOrderedList().run()}
      >
        <ListOrdered />
      </button>
    </>
  )
}
export function TableActions({ editor, edit }: { editor: Editor; edit: (pos?: number) => void }) {
  const table = findTable(editor.state.selection.$from)
  const insideList = editor.isActive('listItem')
  return (
    <>
      <button title={table ? '编辑表题' : '插入表格'} disabled={insideList} onClick={() => edit(table?.pos)}>
        <Table2 />
      </button>
      {table && (
        <div className="lr-row" role="group" aria-label="表格操作">
          {changes.map(([name, cmd]) => (
            <button
              key={name}
              disabled={!cmd(editor.state)}
              onClick={() => {
                if (name === '删除表格' && !window.confirm('删除此表格？')) return
                cmd(editor.state, editor.view.dispatch)
                editor.view.focus()
              }}
            >
              {name}
            </button>
          ))}
        </div>
      )}
    </>
  )
}
