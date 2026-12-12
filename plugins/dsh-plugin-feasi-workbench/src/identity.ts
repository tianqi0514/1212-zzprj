import { Extension, type JSONContent } from '@tiptap/core'
import { Plugin } from '@tiptap/pm/state'
import type { Node as ProseNode } from '@tiptap/pm/model'

export function ensureIds(doc: JSONContent): JSONContent {
  const seen = new Set<string>()
  return {
    ...doc,
    content: doc.content?.map((block) => {
      let id = block.attrs?.blockId
      if (!id || seen.has(id)) id = crypto.randomUUID()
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
        types: ['paragraph', 'heading'],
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
          state.doc.forEach((node, offset) => {
            if (!node.isTextblock) return
            const a = node.attrs
            const id = a.blockId && !seen.has(a.blockId) ? a.blockId : crypto.randomUUID()
            seen.add(id)
            const before = previous.get(id)
            const changed = !before || !before.content.eq(node.content) || before.type !== node.type
            if (a.blockId !== id || (changed && a.owner !== 'human')) {
              tr.setNodeMarkup(offset, undefined, { ...a, blockId: id, owner: changed ? 'human' : a.owner })
            }
          })
          return tr.docChanged ? tr : null
        },
      }),
    ]
  },
})
