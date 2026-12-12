import { randomUUID } from './runtime.ts'
import { Extension, type JSONContent } from '@tiptap/core'
import { Plugin } from '@tiptap/pm/state'
import { isHistoryTransaction } from '@tiptap/pm/history'
import type { Node as ProseNode } from '@tiptap/pm/model'

export function ensureIds(doc: JSONContent): JSONContent {
  const seen = new Set<string>()
  return {
    ...doc,
    content: doc.content?.map((block) => {
      let id = block.attrs?.blockId
      if (!id || seen.has(id)) id = randomUUID()
      seen.add(id)
      return { ...block, attrs: { ...block.attrs, blockId: id, owner: block.attrs?.owner ?? 'system' } }
    }),
  }
}

export const Identity = Extension.create({
  name: 'identity',
  addGlobalAttributes() {
    return [
      {
        types: ['paragraph', 'heading', 'table', 'image', 'bulletList', 'orderedList'],
        attributes: {
          blockId: {
            default: null,
            keepOnSplit: false,
            parseHTML: () => null,
            renderHTML: (a) => (a.blockId ? { 'data-block-id': a.blockId } : {}),
          },
          owner: { default: 'system', parseHTML: () => 'human', renderHTML: () => ({}) },
        },
      },
    ]
  },
  addProseMirrorPlugins() {
    return [
      new Plugin({
        appendTransaction(transactions, old, state) {
          if (!transactions.some((t) => t.docChanged)) return
          const previous = new Map<string, ProseNode>(),
            seen = new Set<string>()
          old.doc.forEach((n) => previous.set(n.attrs.blockId, n))
          const tr = state.tr
          const live = !!state.schema.nodes.crossReference
          // The archive retires deleted IDs. Undo after an autosave must create
          // new bindings for restored rows or blocks, without renaming survivors.
          const restoring = live && transactions.some(isHistoryTransaction)
          const priorIds = new Set<string>()
          if (restoring)
            old.doc.descendants((n) => {
              const id = n.attrs.blockId || n.attrs.rowId || n.attrs.cellId
              if (id) priorIds.add(id)
            })
          // Stable IDs belong to top-level blocks and logical rows/cells. A list
          // wrapper can carry a paragraph's old identity, but never duplicate it.
          const unique = (requested?: string) => {
            const id =
              requested && !seen.has(requested) && (!restoring || priorIds.has(requested))
                ? requested
                : randomUUID()
            seen.add(id)
            return id
          }
          state.doc.forEach((node, offset) => {
            if (!('blockId' in node.attrs)) return
            const a = node.attrs
            const list = node.type.name === 'orderedList' || node.type.name === 'bulletList'
            const nested = list && node.firstChild?.firstChild?.attrs.blockId
            const id = unique(a.blockId || nested)
            const before = previous.get(id)
            if (a.blockId !== id) tr.setNodeAttribute(offset, 'blockId', id)
            if (a.owner !== 'human' && !before?.eq(node)) tr.setNodeAttribute(offset, 'owner', 'human')
            if (list && node.type.name === 'orderedList' && a.type) tr.setNodeAttribute(offset, 'type', null)
            if (list || node.type.name === 'table') {
              node.descendants((child, relative) => {
                const pos = offset + relative + 1
                if (child.type.name === 'paragraph' && child.attrs.blockId)
                  tr.setNodeAttribute(pos, 'blockId', null)
                const key = 'rowId' in child.attrs ? 'rowId' : 'cellId' in child.attrs ? 'cellId' : null
                if (key) {
                  const token = unique(child.attrs[key])
                  if (token !== child.attrs[key]) tr.setNodeAttribute(pos, key, token)
                }
              })
            }
          })
          // A bold range may span a metric or note. Styling belongs to text;
          // adding marks to a server-bound atom would make its JSON invalid.
          if (live)
            state.doc.descendants((node, pos) => {
              if (node.isInline && !node.isText && node.marks.length) tr.removeMark(pos, pos + node.nodeSize)
            })
          return tr.docChanged ? tr : null
        },
      }),
    ]
  },
})
