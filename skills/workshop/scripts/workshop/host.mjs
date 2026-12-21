import fs from 'node:fs'
import path from 'node:path'

const folders = (process.env.PATH || '').split(path.delimiter).filter(path.isAbsolute)

export const hostPath = folders.join(path.delimiter)
export const editorDisconnected = 74

export async function matchesEditor(response, stateId) {
  if (!response.ok || !stateId) return false
  const health = await response.json()
  return health?.app === 'lavish-axi' && health.state_id === stateId
}

export function executable(name) {
  const filename = process.platform === 'win32' ? name + (name === 'npm' ? '.cmd' : '.exe') : name
  for (const folder of folders) {
    const file = path.join(folder, filename)
    try {
      fs.accessSync(file, fs.constants.X_OK)
      if (fs.statSync(file).isFile()) return file
    } catch (error) {
      if (!['ENOENT', 'EACCES', 'ENOTDIR'].includes(error.code)) throw error
    }
  }
}

const base = [
  'HOME', 'USER', 'LANG', 'LC_ALL', 'TMPDIR', 'TEMP', 'TMP', 'SystemRoot', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
  'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME', 'XDG_STATE_HOME',
  'HTTPS_PROXY', 'HTTP_PROXY', 'NO_PROXY', 'https_proxy', 'http_proxy', 'no_proxy',
  'NODE_EXTRA_CA_CERTS', 'SSL_CERT_FILE', 'SSL_CERT_DIR',
]

export function hostEnv(...keys) {
  const env = { PATH: hostPath }
  for (const key of [...base, ...keys]) {
    if (process.env[key] !== undefined) env[key] = process.env[key]
  }
  return env
}
