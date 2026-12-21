import fs from 'node:fs'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { hostEnv } from './host.mjs'

export function publicationVersion(staging) {
  const current = path.join(staging, 'current')
  try {
    return fs.lstatSync(current).isSymbolicLink() ? fs.readlinkSync(current) : fs.readFileSync(current, 'utf8')
  } catch (error) {
    if (error.code !== 'ENOENT') throw error
  }
}

export function switchPublication(staging, moves) {
  const from = path.join(staging, 'publish')
  const to = path.join(staging, 'current')
  if (!moves) return fs.renameSync(from, to)
  const shell = path.join(process.env.SystemRoot, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
  try {
    execFileSync(shell, ['-NoProfile', '-NonInteractive', '-Command', transaction], {
      input: Buffer.from(JSON.stringify([{ from, to }, ...moves])).toString('base64'),
      env: hostEnv(), timeout: 4000, windowsHide: true, stdio: 'pipe',
    })
  } catch (error) {
    if (publicationVersion(staging) === 'new') return
    throw Error('Could not publish the Workshop review. Retry this command.', { cause: error })
  }
}

const transaction = `
$ErrorActionPreference = 'Stop'
$moves = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd())) | ConvertFrom-Json
Add-Type -Name Publication -Namespace Workshop -UsingNamespace System,System.Runtime.InteropServices -MemberDefinition @'
[DllImport("ktmw32.dll", SetLastError=true)]
public static extern IntPtr CreateTransaction(IntPtr a, IntPtr b, int c, int d, int e, int timeout, IntPtr description);
[DllImport("ktmw32.dll", SetLastError=true)]
public static extern bool CommitTransaction(IntPtr transaction);
[DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
public static extern bool MoveFileTransacted(string from, string to, IntPtr progress, IntPtr data, int flags, IntPtr transaction);
[DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
public static extern bool DeleteFileTransacted(string file, IntPtr transaction);
[DllImport("kernel32.dll")]
public static extern bool CloseHandle(IntPtr handle);
'@
$zero = [IntPtr]::Zero
$tx = [Workshop.Publication]::CreateTransaction($zero, $zero, 0, 0, 0, 3000, $zero)
if ($tx -eq [IntPtr](-1)) { throw 'Could not start Workshop publication' }
try {
  foreach ($move in $moves) {
    if ($move.from) {
      $ok = [Workshop.Publication]::MoveFileTransacted($move.from, $move.to, $zero, $zero, 1, $tx)
    } else {
      $ok = [Workshop.Publication]::DeleteFileTransacted($move.to, $tx)
    }
    if (!$ok) { throw 'Could not stage Workshop publication' }
  }
  if (![Workshop.Publication]::CommitTransaction($tx)) { throw 'Could not commit Workshop publication' }
} finally {
  [void][Workshop.Publication]::CloseHandle($tx)
}
`
