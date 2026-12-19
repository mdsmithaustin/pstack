import fs from 'node:fs'
import path from 'node:path'
import { build } from 'esbuild'
import { editor } from './bridge.mjs'

const read = (p) => fs.readFileSync(p, 'utf8')
const notices = read('NOTICE.txt')
for (const pkg of ['lavish-axi', '@openuidev/react-lang']) {
  const folder = 'node_modules/' + pkg
  if (
    !notices.includes(read(folder + '/LICENSE').trim()) ||
    !notices.includes(pkg + '@' + JSON.parse(read(folder + '/package.json')).version)
  )
    throw Error('Update the Workshop notice for ' + pkg)
}
editor('.')
fs.mkdirSync('assets')
const bundle = await build({
  entryPoints: ['app.jsx'],
  bundle: true,
  minify: true,
  metafile: true,
  legalComments: 'inline',
  define: { 'process.env.NODE_ENV': '"production"' },
  outfile: 'assets/app.js',
})
fs.copyFileSync('node_modules/mermaid/dist/mermaid.min.js', 'assets/mermaid.min.js')
const licenses = new Set([
  notices,
  read('editor/THIRD-PARTY-NOTICES.md'),
  read('node_modules/mermaid/THIRD_PARTY_NOTICES'),
])
for (const file of [...Object.keys(bundle.metafile.inputs), 'node_modules/mermaid/dist/mermaid.min.js']) {
  if (!file.startsWith('node_modules/')) continue
  let dir = path.dirname(file)
  while (dir !== '.') {
    const license = fs.readdirSync(dir).find((s) => /^licen[cs]e(\.(txt|md))?$/i.test(s))
    if (license) {
      if (!notices.includes(read(dir + '/' + license).trim()))
        licenses.add(dir + '\n' + read(dir + '/' + license))
      break
    }
    dir = path.dirname(dir)
  }
}
fs.writeFileSync('assets/NOTICE.txt', [...licenses].join('\n\n'))
