import React from 'react'
import { createLibrary, defineComponent, Renderer, useRenderNode } from '@openuidev/react-lang'
import { z } from 'zod/v4'
import { ExampleChart } from './LiveMap.jsx'
import { formats, project, history } from './simulation.mjs'

function Tabs({ name, labels, value, select }) {
  return <div className="example-views" role="group" aria-label={name}>
    {labels.map((label, index) => (
      <button type="button" key={index} aria-pressed={value === index} onClick={() => select(index)}>
        {label}
      </button>
    ))}
  </div>
}

function Layout({ scene, path, state, update, frame: { position } }) {
  const { narrow = true, open = false, draft = '' } = state
  const shown = open || path.rest === 'visible'
  return <>
    <div className="try-line">
      <Tabs name="Window width" labels={['Wide', 'Narrow']} value={Number(narrow)}
        select={i => update({ narrow: !!i }, i ? 'Narrow' : 'Wide')} />
      <span>Try typing while the panel is open.</span>
    </div>
    <div className="try-viewport" data-width={narrow ? 'narrow' : 'wide'} data-position={position}>
      <div className="try-main" inert={position === 'drawer' || position === 'page'}>
        <b>{scene.main.title}</b>
        {scene.main.detail && <div>{scene.main.detail}</div>}
        <textarea aria-label="Example draft" value={draft} placeholder="Try typing here…" rows={2}
          onChange={e => update({ draft: e.target.value }, 'Edit draft')} />
        {!shown && <button type="button" onClick={() => update({ open: true }, 'Open panel')}>
          {path.rest === 'rail' ? <>{scene.panel} <span>{scene.summary}</span> ↗</> : 'Open ' + scene.panel}
        </button>}
      </div>
      {shown && <div className="try-panel">
        <div><b>{scene.panel} · Highlights</b>
          {path.rest !== 'visible' && <button type="button" onClick={() => update({ open: false }, 'Close panel')}>
            {position === 'page' ? 'Back' : 'Close'}
          </button>}
        </div>
        {scene.rows.map(({ label, value }, i) => <div key={i}><span>{label}</span><b>{value}</b></div>)}
      </div>}
    </div>
  </>
}

function Document({ scene, path, view }) {
  const groups = new Map()
  scene.items.forEach((item, i) => {
    const { tag, section = '' } = path.marks[i]
    if (!groups.has(section)) groups.set(section, [])
    groups.get(section).push({ ...item, tag })
  })
  if (view === 'Markdown') {
    const source = [...groups].map(([name, items]) =>
      (name ? '## ' + name + '\n\n' : '') + items.map(({ tag, title, detail }) =>
        '- ' + (tag ? '**' + tag + '** · ' : '') + title + (detail ? ' — ' + detail : '')
      ).join('\n')
    ).join('\n\n')
    return <pre aria-label="Markdown source">{source}</pre>
  }
  return <div className="try-paper">
    {[...groups].map(([name, items]) => <div key={name}>
      {name && <div className="try-section">{name}</div>}
      {items.map(({ title, detail, tag }, i) => <div className="try-entry" key={i}>
        <div><b>{title}</b>{detail && <div>{detail}</div>}</div>
        {tag && <span>{tag}</span>}
      </div>)}
    </div>)}
  </div>
}

function Actions({ frame, state, update, path, diagram = false }) {
  const independent = path.controls === 'separate'
  const step = diagram && independent ? state.sandbox ?? 0 : state.step ?? 0
  const available = frame.edges.filter(e => e.from === frame.ids[step])
  return <div className="sim-actions">
    {available.map(({action, to}) => <button type="button" key={action}
      disabled={diagram && path.controls === 'read'}
      onClick={() => update({ [diagram && independent ? 'sandbox' : 'step']: frame.ids.indexOf(to) },
        (independent && diagram ? 'Diagram · ' : '') + action)}>{action}</button>)}
    {!available.length && <span>End of this path</span>}
  </div>
}

function Fields({ rows }) {
  return <div className="try-paper">{rows.map(({label,value,detail}, i) =>
    <div className="try-entry" key={i}>
      <div><b>{label}</b>{detail && <div>{detail}</div>}</div>
      <span>{value}</span>
    </div>)}</div>
}

function Prototype(props) {
  const { scene, frame, state, update } = props
  return <div className="sim-surface" role="group" aria-label="Prototype">
    <div className="sim-caption">Prototype</div>
    {scene.inputs?.map(({label, value}, i) =>
      <label key={i}>{label}<input maxLength={240} value={state.input?.[i] ?? value}
        onChange={e => update({input: {...state.input, [i]: e.target.value}}, 'Edit ' + label)} /></label>)}
    {scene.nodes ?
      <div className="sim-screen" aria-live="polite">
        {frame.current !== frame.rows[1].value && <span>{frame.current}</span>}
        <strong>{frame.rows[1].value}</strong>
        {frame.rows[1].detail && <div>{frame.rows[1].detail}</div>}
        {frame.rows.slice(2,scene.inputs ? -scene.inputs.length : undefined).map(({label,value},i) => <div key={i}>{label} · {value}</div>)}
      </div>
    : <Fields rows={frame.rows} />}
    <Actions {...props} />
    {state.events?.length > 0 && <span className="try-note" aria-live="polite">
      Last action · {state.events.at(-1).action}
    </span>}
  </div>
}

function States(props) {
  const {scene, frame, state, path, update} = props
  const step = (path.controls === 'separate' ? state.sandbox : state.step) ?? 0
  const previous = path.states?.[step - 1]
  const unchanged = previous && previous.values.every((v,i) => frame.rows[i].value === v)
  return <section className="sim-surface" aria-label="State chart">
    <div className="sim-caption">State chart{path.controls === 'read' ? ' · read only' :
      path.controls === 'separate' ? ' · independent' : ''}</div>
    <ExampleChart {...frame} step={step} />
    {!scene.nodes &&
      <div className="try-graph" role="group" aria-label="State transitions">
        {frame.labels.map((name, i) => <React.Fragment key={i}>
          {i > 0 && <span className="try-edge">{scene.events[i - 1]} →</span>}
          <button type="button" aria-current={step === i ? 'step' : undefined}
            onClick={() => update({step:i}, 'Inspect ' + name)}>{name}</button>
        </React.Fragment>)}
      </div>}
    <strong aria-live="polite">Current state · {frame.labels[step]}</strong>
    {scene.kind === 'flow' && state.view !== 'Both' && <div className="try-paper">
      {frame.rows.map(({label, value}, i) =>
        <div key={i} className="try-field"><span>{label}</span><div>
          {previous && value !== previous.values[i] && <><del>{previous.values[i]}</del> → </>}
          <b>{value}</b></div></div>)}
      {unchanged && <span>No change after {scene.events[step - 1]}</span>}
    </div>}
    <Actions {...props} diagram />
  </section>
}

function Agenda({scene, frame, state, update}) {
  return <>
    <Fields rows={frame.rows}/>
    {!state.fired ? <button type="button" onClick={() => update({fired:true}, scene.event)}>{scene.event}</button>
      : <div className="sim-notice" role="status">{frame.message}</div>}
  </>
}

function Source({scene, frame, update}) {
  return <div className="sim-pair">
    <div className="sim-surface">
      <label>{scene.source}<textarea rows={3} maxLength={240} value={frame.rows[0].value}
        onChange={e => update({input:[e.target.value]}, 'Edit ' + scene.source)} /></label>
      <b>Recorded answer</b><span>{scene.other}</span>
    </div>
    <div className="sim-surface" aria-live="polite">
      <strong>{scene.target}</strong><div>{frame.rows[2].value}</div>
      <div className="sim-notice">{frame.message}</div>
      {!frame.same && <div className="sim-actions">
        <button type="button" onClick={() => update({input:[scene.other]}, 'Match recorded answer')}>Match recorded answer</button>
      </div>}
    </div>
  </div>
}

function Diff({frame, state, update}) {
  return <>
    <div className="try-paper">{frame.rows.map(({label, before, after, detail}, i) =>
      <div key={i} className="sim-change">
        <div className="try-line"><b>{label}</b><span>{detail}</span></div>
        {!state.fired ? <>
          <input aria-label={'Edit ' + label} value={before} maxLength={240}
            onChange={e => update({ input: {...state.input, [i]: e.target.value} }, 'Edit ' + label)} />
          <div>Suggestion · <ins>{after}</ins></div>
        </> : <div>{detail === 'Applied' ? <><del>{before}</del> <ins>{after}</ins></> :
          <>{before} · {['Dropped','Declined'].includes(detail) ? <del>{after}</del> : <ins>{after}</ins>}</>}</div>}
        {detail === 'Suggested' && <div className="sim-actions">
          {['Accept', 'Decline'].map(verb => <button type="button" key={verb}
            onClick={() => update({review:{...state.review,[i]:verb === 'Accept' ? 'Applied' : 'Declined'}}, verb + ' ' + label)}>
            {verb}</button>)}
        </div>}
      </div>)}</div>
    {!state.fired && <button type="button" onClick={() => update({fired:true}, 'Stop typing')}>Stop typing</button>}
  </>
}

function Notice({scene, frame, state, update}) {
  return <div className="sim-surface">
    <strong>{frame.rows[0].value}</strong>
    {frame.message && <div className="sim-notice" role="status">{frame.message}</div>}
    {frame.blocked ? <div className="sim-actions">
      <button type="button" onClick={() => update({pending:false, allowed:true}, 'Continue')}>Continue example</button>
      <button type="button" onClick={() => update({pending:false}, 'Cancel')}>Cancel</button>
    </div> : <button type="button" onClick={() => update({count:(state.count ?? 0)+1, pending:true},scene.action)}>
      {scene.action}</button>}
    <span>Attempts · {state.count ?? 0}</span>
  </div>
}

function Trace({scene, state}) {
  return <ol className="sim-trace">{history(scene,state).map(({ action, rows },i) =>
    <li key={i}><b>{action}</b><div>{rows.map(r => r.label + ' · ' + r.value +
      (r.detail ? ' (' + r.detail + ')' : '')).join('  /  ')}</div></li>)}</ol>
}

function Code({scene, state}) {
  const lines = ['// Illustrative replay · ' + JSON.stringify(scene.paths[state.option ?? 0].label)]
  let previous
  for (const {action, rows} of history(scene,state)) {
    const values = Object.fromEntries(rows.map(({label,value,detail}) => [label,detail ? { value, detail } : value]))
    if (!previous) lines.push('const current = ' + JSON.stringify(values,null,2))
    else {
      lines.push('', '// ' + JSON.stringify(action))
      for (const label of Object.keys(previous)) if (!Object.hasOwn(values,label)) lines.push('delete current[' + JSON.stringify(label) + ']')
      for (const [label,value] of Object.entries(values)) if (JSON.stringify(previous[label]) !== JSON.stringify(value))
        lines.push('current[' + JSON.stringify(label) + '] = ' + JSON.stringify(value))
    }
    previous = values
  }
  return <pre aria-label="JavaScript replay"><code>{[...lines,'','console.table(current)'].join('\n')}</code></pre>
}

function Words(props) {
  const {scene, path, frame, view} = props
  if (scene.kind === 'document' && view === 'Markdown') return <Document {...props}/>
  const md = view === 'Markdown'
  const lines = frame.rows.map(({label,value,detail}) =>
    (md ? '- **' + label + '**' : label) + ' · ' + value + (detail ? ' — ' + detail : ''))
  return <pre aria-label={md ? 'Markdown source' : 'Plain text example'}>
    {[(md ? '### ' : '') + path.label, '', ...lines, frame.message].join('\n').trim()}</pre>
}

const Trial = React.createContext(null)
const panels = { Layout, Document, Prototype, States, Agenda, Source, Diff, Notice, Trace, Code, Words }
const blocks = Object.entries(panels).map(([name, Panel]) => defineComponent({
  name, props:z.object({version:z.string()}), component: () => <Panel {...React.useContext(Trial)} />,
}))
const Surface = defineComponent({
  name:'Surface', props:z.object({children:z.array(z.union(blocks.map(b => b.ref)))}),
  component: ({props}) => {
    const render = useRenderNode()
    return <div className={props.children.length > 1 ? 'sim-pair' : 'sim-single'}>
      {props.children.map((node, i) => <React.Fragment key={i}>{render(node)}</React.Fragment>)}
    </div>
  },
})
const library = createLibrary({root:'Surface',components:[Surface,...blocks]})
const previews = {layout:'Layout',document:'Document',agenda:'Agenda',source:'Source',diff:'Diff',notice:'Notice'}
const readers = {'Plain text':'Words',Markdown:'Words',Code:'Code',Trace:'Trace',States:'States'}

export function Comparison({ scene, state, update }) {
  const option = state.option ?? 0
  const choices = formats(scene)
  const view = choices.includes(state.view) ? state.view : choices[0]
  const names = view === 'Both' ? ['Prototype','States'] : [readers[view] ?? previews[scene.kind] ?? 'Prototype']
  const response = 'root = Surface([' + names.map((_,i) => 'panel'+i).join(', ') + '])\n' +
    names.map((name,i) => 'panel'+i+' = '+name+'("1")').join('\n')
  const frame = project(scene,state)
  return <section className="try-stage" id={'illustration-' + scene.id} aria-label="Interactive example">
    <strong>{scene.task}</strong>
    <div className="try-line">
      <Tabs name="Example view" labels={choices} value={choices.indexOf(view)}
        select={i => update({ view: choices[i] })} />
      <button type="button" className="link" onClick={() => update({ reset:true })}>Reset example</button>
    </div>
    {scene.paths.length > 1 && <Tabs name="Compare without answering" labels={scene.paths.map(p => p.label)}
      value={option} select={option => update({option})} />}
    <Trial.Provider value={{ scene, state, frame, view, path:scene.paths[option], update }}>
      <Renderer key={view} library={library} response={response} isStreaming={false}/>
    </Trial.Provider>
    <div className="try-note">Simulation only. Your answer stays unchanged.</div>
  </section>
}
