import React, { useEffect, useRef, useState } from 'react'
import {
  schema,
  defaultMarkdownParser as parser,
  defaultMarkdownSerializer as writer,
} from 'prosemirror-markdown'
import { EditorState, TextSelection } from 'prosemirror-state'
import { EditorView } from 'prosemirror-view'
import { undo, redo, history } from 'prosemirror-history'
import { baseKeymap, toggleMark, setBlockType, wrapIn } from 'prosemirror-commands'
import { keymap } from 'prosemirror-keymap'
import { inputRules, textblockTypeInputRule, wrappingInputRule, undoInputRule } from 'prosemirror-inputrules'
import { wrapInList, splitListItem, liftListItem } from 'prosemirror-schema-list'

const n = schema.nodes
const commands = {
  Paragraph: setBlockType(n.paragraph),
  Heading: setBlockType(n.heading, { level: 2 }),
  Subheading: setBlockType(n.heading, { level: 3 }),
  List: wrapInList(n.bullet_list),
  Quote: wrapIn(n.blockquote),
  Bold: toggleMark(schema.marks.strong),
  Italic: toggleMark(schema.marks.em),
  Undo: undo,
  Redo: redo,
}
const symbols = ['¶', 'H2', 'H3', '☷', '❞', 'B', 'I', '↶', '↷']
const plugins = () => [
  history(),
  inputRules({
    rules: [
      textblockTypeInputRule(/^(#{1,3})\s$/, n.heading, (x) => ({ level: x[1].length })),
      wrappingInputRule(/^>\s$/, n.blockquote),
      wrappingInputRule(/^[-*]\s$/, n.bullet_list),
      wrappingInputRule(/^1\.\s$/, n.ordered_list),
    ],
  }),
  keymap({
    'Mod-b': commands.Bold,
    'Mod-i': commands.Italic,
    'Mod-z': undo,
    'Mod-Shift-z': redo,
    Enter: splitListItem(n.list_item),
    Backspace: undoInputRule,
    'Mod-[': liftListItem(n.list_item),
  }),
  keymap(baseKeymap),
]
function parse(text) {
  const doc = parser.parse(text)
  // Imported Markdown must never fetch an image or activate an external link.
  let protectedContent = false
  doc.descendants((node) => {
    if (node.type === n.image || node.marks.some((mark) => mark.type === schema.marks.link))
      protectedContent = true
  })
  return protectedContent ? null : doc
}
export function Writer({ value, change, quote, locked, api }) {
  const host = useRef(),
    editor = useRef(),
    latest = useRef(),
    sourceBox = useRef()
  const [source, toggle] = useState(false),
    [menu, show] = useState(false)
  latest.current = { value, change, locked }
  const raw = source || (!editor.current && !parse(value))
  useEffect(() => {
    if (raw) return
    function state(doc) {
      return EditorState.create({ doc, plugins: plugins() })
    }
    const view = new EditorView(host.current, {
      state: state(parse(value)),
      editable: () => !latest.current.locked,
      attributes: { role: 'textbox', 'aria-label': 'Working brief', 'aria-multiline': 'true' },
      handleKeyDown(v, e) {
        if (e.key === '/' && !v.state.selection.$from.parent.content.size) {
          show(true)
          requestAnimationFrame(() => host.current?.parentNode.querySelector('.block-menu button')?.focus())
          return true
        }
        return false
      },
      handlePaste(v, e) {
        const text = e.clipboardData?.getData('text/plain')
        if (text) {
          v.dispatch(v.state.tr.insertText(text))
          return true
        }
        return true
      },
      handleDrop: () => true,
      dispatchTransaction(tr) {
        view.updateState(view.state.apply(tr))
        if (tr.docChanged) {
          const text = writer.serialize(view.state.doc)
          latest.current.value = text
          latest.current.change(text)
        }
        const { from, to } = view.state.selection
        quote.current = view.state.doc.textBetween(from, to, ' ').slice(0, 800)
      },
    })
    editor.current = view
    return () => {
      view.destroy()
      editor.current = null
    }
  }, [raw])
  useEffect(() => {
    const view = editor.current
    if (!view) return
    view.setProps({ editable: () => !locked })
    if (writer.serialize(view.state.doc) !== value && !view.state.doc.eq(parse(value))) {
      const doc = parse(value)
      if (!doc) {
        toggle(true)
        return
      }
      view.updateState(EditorState.create({ doc, plugins: plugins() }))
      quote.current = ''
    }
  }, [value, locked])
  api.current = {
    find(text) {
      if (raw) {
        const i = value.indexOf(text)
        if (i < 0 || value.lastIndexOf(text) !== i) return false
        sourceBox.current.focus()
        sourceBox.current.setSelectionRange(i, i + text.length)
        return true
      }
      const v = editor.current
      let hits = []
      v.state.doc.descendants((node, pos) => {
        if (!node.isTextblock) return
        const i = node.textContent.indexOf(text)
        if (i >= 0) hits.push(node.textContent.lastIndexOf(text) === i ? pos + 1 + i : null)
      })
      if (hits.length !== 1 || hits[0] == null) return false
      v.dispatch(
        v.state.tr
          .setSelection(TextSelection.create(v.state.doc, hits[0], hits[0] + text.length))
          .scrollIntoView(),
      )
      v.focus()
      return true
    },
  }
  function run(k) {
    const v = editor.current
    show(false)
    commands[k](v.state, v.dispatch)
    v.focus()
  }
  return (
    <div className="writer">
      <div className="typebar" role="group" aria-label="Formatting">
        {!raw &&
          Object.keys(commands).map((k, i) => (
            <button
              key={k}
              type="button"
              title={k}
              aria-label={symbols[i] + ' ' + k}
              disabled={locked}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => run(k)}
            >
              {symbols[i]}
            </button>
          ))}
        <button
          className="source-toggle"
          disabled={raw && !parse(value)}
          onClick={() => {
            show(false)
            toggle(!raw)
            quote.current = ''
          }}
        >
          {raw ? 'Formatted' : 'Markdown'}
        </button>
      </div>
      {menu && (
        <div
          className="block-menu"
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              show(false)
              editor.current.focus()
            }
          }}
        >
          {Object.keys(commands)
            .slice(0, 5)
            .map((k) => (
              <button key={k} onClick={() => run(k)}>
                {k}
              </button>
            ))}
        </div>
      )}
      {raw ? (
        <textarea
          className="md-source"
          ref={sourceBox}
          aria-label="Markdown source"
          readOnly={locked}
          value={value}
          onChange={(e) => change(e.target.value)}
          onSelect={(e) => {
            quote.current = value.slice(e.target.selectionStart, e.target.selectionEnd).slice(0, 800)
          }}
        />
      ) : (
        <div ref={host} />
      )}
      <div className="editor-hint">
        {raw
          ? 'Links and images stay in source mode.'
          : 'Type / on an empty line for blocks. Select words to pin a note.'}
      </div>
    </div>
  )
}
