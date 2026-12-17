import { execFile } from 'node:child_process'
import { resolve } from 'node:path'
import type { ExtensionAPI } from '@earendil-works/pi-coding-agent'

export default function workshop(pi: ExtensionAPI) {
  let child: ReturnType<typeof execFile> | undefined
  function stop() {
    child?.kill()
    child = undefined
  }
  pi.on('session_shutdown', stop)
  pi.registerCommand('workshop-watch', {
    description: 'Watch one Workshop directory for a lead check or review. Use stop to cancel.',
    handler: async (args, ctx) => {
      stop()
      const folder = args.trim()
      if (!folder || folder === 'stop') return
      const script = resolve(import.meta.dirname, 'workshop.mjs')
      const task = execFile(
        process.execPath,
        [script, 'signal', resolve(ctx.cwd, folder)],
        (error, output) => {
          if (task !== child) return
          child = undefined
          if (error) return ctx.ui.notify('Workshop watch failed. Check the session status.', 'error')
          const event = output.trim()
          if (!['Workshop · check', 'Workshop · review', 'Workshop · alignment'].includes(event)) return
          pi.sendMessage(
            {
              customType: 'workshop',
              content: event + '. Check the supervised workshop status.',
              display: true,
            },
            { triggerTurn: true, deliverAs: 'followUp' },
          )
        },
      )
      child = task
    },
  })
}
