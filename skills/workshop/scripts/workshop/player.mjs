const get = selector => document.querySelector(selector)
const steps = JSON.parse(get('#pages').textContent)
const dialog = get('dialog')
const image = get('figure img')
const hit = get('#hit')
let index = 0
function button(parent, text, jump) {
  const node = document.createElement('button')
  node.textContent = text
  node.onclick = () => show(jump)
  get(parent).append(node)
  return node
}
const tabs = steps.map(({ title }, i) => {
  const tab = button('#steps', i + 1, i)
  tab.title = title
  return tab
})
function show(i) {
  index = (i + steps.length) % steps.length
  const s = steps[index]
  get('small').textContent = (index + 1) + ' / ' + steps.length + '   ·   ' + s.kind
  get('h1').textContent = s.title
  get('p').textContent = s.image ? s.body : s.facts || ''
  get('aside').scrollTop = 0
  get('#links').replaceChildren()
  for (const to of s.links || []) button('#links', 'Follow → ' + steps[to].title, to)
  get('#next').textContent = (s.action || (index + 1 === steps.length ? 'Start again' : 'Next')) + ' →'
  get('#back').disabled = !index
  get('figure').hidden = !s.image
  get('article').hidden = !!s.image
  if (s.image) {
    image.src = 'references/' + s.image + '.png'
    image.alt = s.title + ' · Enlarge'
    hit.hidden = !s.hit
    if (s.hit) {
      const [left, top, width, height] = s.hit.map(value => value + '%')
      Object.assign(hit.style, { left, top, width, height })
      hit.setAttribute('aria-label', s.action)
    }
  } else {
    const card = get('article')
    card.textContent = s.body
    for (const row of s.rows || []) {
      const line = document.createElement('div')
      line.textContent = row
      card.append(line)
    }
    card.scrollTop = 0
  }
  tabs.forEach((tab, k) => tab.setAttribute('aria-current', k === index))
  tabs[index].scrollIntoView({ block: 'nearest', inline: 'nearest' })
}
get('#back').onclick = () => show(index - 1)
hit.onclick = get('#next').onclick = () => show(index + 1)
image.onclick = () => {
  get('dialog img').src = image.src
  dialog.showModal()
}
image.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') image.click() }
dialog.onclick = () => dialog.close()
document.onkeydown = e => {
  if (dialog.open) return
  if (e.key === 'ArrowRight') show(index + 1)
  if (e.key === 'ArrowLeft' && index) show(index - 1)
}
show(0)
