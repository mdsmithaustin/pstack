function checkPaths(text, field) {
  if (/localhost|127\.0\.0\.1|file:\/\/|\/(?:Users|home)\//i.test(text))
    throw Error(`Remove private paths from ${field} before sharing.`)
}

export function checkSpec({ title, brief }) {
  checkPaths(title, 'the Spec title')
  checkPaths(brief, 'the brief')
  if (/!\[|<img|\[\/?comment:/i.test(brief))
    throw Error('Remove comment markers and embedded images from the shared prose first.')
}

export function checkFigJam({ title, intro, items }) {
  checkPaths(title, 'the FigJam title')
  checkPaths(intro, 'the FigJam introduction')
  items.forEach(({ text }, index) => checkPaths(text, `FigJam sticky ${index + 1}`))
}
