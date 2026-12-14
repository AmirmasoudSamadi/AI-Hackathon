import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { QueueData } from '../types'

// Side panel for the team merge queue (Claude desktop app).
// Data comes from `merge-queue/queue.sh json` in the team repo, every 30 seconds.

const PANE = 'merge-queue'
const TITLE = 'Merge queue'
const REFRESH_MS = 30_000
const WAITING_ROWS = 4
const HISTORY_ROWS = 6

const data = atom({ plugin: 'merge-queue-panel', key: 'data' } as const, null, { shape: 'queue-1' })
const error = atom({ plugin: 'merge-queue-panel', key: 'error' } as const, '')
const waitingTop = atom({ plugin: 'merge-queue-panel', key: 'waitingTop' } as const, 0)
const historyTop = atom({ plugin: 'merge-queue-panel', key: 'historyTop' } as const, 0)

const ago = (min: number) => (min < 1 ? 'just now' : min < 60 ? `${min} min ago` : `${Math.round(min / 60)} h ago`)
const clamp = (top: number, total: number, rows: number) => Math.max(0, Math.min(top, Math.max(0, total - rows)))

// The team repo's root, or '' when this session is not in one.
let root = ''

async function refresh($: EngineInterface, force = false) {
  if (!root) return
  try {
    const run = await $.process.run(['bash', `${root}/merge-queue/queue.sh`, 'json'], {
      cwd: root,
      timeoutMs: 20_000,
      env: force ? { QUEUE_FETCH_INTERVAL: '0' } : {},
    })
    if (run.exitCode !== 0) throw new Error(run.stderr.trim() || `queue.sh exited ${run.exitCode}`)
    const parsed = JSON.parse(run.stdout) as Omit<QueueData, 'fetchedAt'>
    await update($, data, () => ({ ...parsed, fetchedAt: Date.now() }))
    await update($, error, () => '')
  } catch (err) {
    await update($, error, () => String(err instanceof Error ? err.message : err).slice(0, 200))
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const top = await $.process
      .run(['git', 'rev-parse', '--show-toplevel'], { timeoutMs: 5_000 })
      .catch(() => null)
    const dir = top && top.exitCode === 0 ? top.stdout.trim() : ''
    const hasQueue = dir
      ? (await $.process.run(['test', '-f', `${dir}/merge-queue/queue.sh`], { timeoutMs: 5_000 }).catch(() => null))
          ?.exitCode === 0
      : false
    root = hasQueue ? dir : ''

    if (root) {
      await $.command.register({ name: 'merge-queue', description: 'Show the team merge queue panel' })
      void refresh($)
      $.clock.every(REFRESH_MS, () => void refresh($))
      void $.ui.open({ id: PANE, title: TITLE })
    }

    return next(e)
  })

  on('command.run', { command: 'merge-queue' }, async $ => {
    await $.ui.open({ id: PANE, title: TITLE })
    void refresh($, true)

    return { text: 'Merge queue panel opened.' }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const d = await read($, data)
    const err = await read($, error)

    if (!d) {
      return (
        <Box flexDirection="column" padding="sm" gap="sm">
          <Text dimColor>{err ? `Could not read the queue: ${err}` : 'Loading the merge queue…'}</Text>
        </Box>
      )
    }

    const [holder, ...waiting] = d.queue
    const over = d.turnMin >= d.limitMin
    const wTop = clamp(await read($, waitingTop), waiting.length, WAITING_ROWS)
    const hTop = clamp(await read($, historyTop), d.log.length, HISTORY_ROWS)
    const secs = Math.max(0, Math.round((Date.now() - d.fetchedAt) / 1000))
    const you = (name: string) => (name === d.me ? ' (you)' : '')

    // A section header with ▲/▼ buttons that page a list.
    const header = (
      title: string,
      key: string,
      top: number,
      total: number,
      rows: number,
      move: (by: number) => Promise<unknown>,
    ) => (
      <Box flexDirection="row" justifyContent="space-between" alignItems="center">
        <Text size="caption" dimColor weight="semibold">
          {title} ({total})
        </Text>
        {total > rows && (
          <Box flexDirection="row" gap="xs" alignItems="center">
            <Text size="caption" dimColor tabular>
              {top + 1}–{Math.min(top + rows, total)}
            </Text>
            <Button key={`${key}-up`} label="▲" plain dimColor={top === 0} onPress={() => move(-rows)} />
            <Button key={`${key}-down`} label="▼" plain dimColor={top + rows >= total} onPress={() => move(rows)} />
          </Box>
        )}
      </Box>
    )

    return (
      <Box flexDirection="column" gap="md" padding="sm">
        <Box flexDirection="row" justifyContent="space-between" alignItems="center">
          <Text size="caption" dimColor>
            {d.total} in queue · updated {secs < 5 ? 'just now' : `${secs}s ago`}
            {err ? ' · refresh failed' : ''}
          </Text>
          <Button key="refresh" label="Refresh" plain onPress={() => refresh($, true)} />
        </Box>

        {holder ? (
          <Box flexDirection="column" gap="xs" borderStyle="round" borderColor={over ? 'warning' : 'success'} padding="sm">
            <Text size="caption" color={over ? 'warning' : 'success'} weight="semibold">
              HAS THE TURN · {d.turnMin} min{over ? ` (over ${d.limitMin} min limit)` : ''}
            </Text>
            <Text weight="semibold">
              {holder.name}
              {you(holder.name)} <Text dimColor mono>{holder.branch}</Text>
            </Text>
            {holder.message ? <Text dimColor>“{holder.message}”</Text> : null}
          </Box>
        ) : (
          <Box borderStyle="round" borderColor="subtle" padding="sm">
            <Text dimColor>Nobody has the turn. Use /commit to get in line.</Text>
          </Box>
        )}

        <Box flexDirection="column" gap="sm">
          {header('WAITING', 'waiting', wTop, waiting.length, WAITING_ROWS, by =>
            update($, waitingTop, t => clamp(t + by, waiting.length, WAITING_ROWS)),
          )}
          {waiting.length === 0 && <Text dimColor>Nobody waiting.</Text>}
          {waiting.slice(wTop, wTop + WAITING_ROWS).map((p, i) => (
            <Box flexDirection="column">
              <Text>
                {wTop + i + 2}. {p.name}
                {you(p.name)} <Text dimColor mono>{p.branch}</Text>
                <Text dimColor> · joined {ago(p.joinedMin)}</Text>
              </Text>
              {p.message ? <Text dimColor maxLines={1}>   “{p.message}”</Text> : null}
            </Box>
          ))}
        </Box>

        <Box flexDirection="column" gap="xs">
          {header(`RECENT ON ${d.main.toUpperCase()}`, 'history', hTop, d.log.length, HISTORY_ROWS, by =>
            update($, historyTop, t => clamp(t + by, d.log.length, HISTORY_ROWS)),
          )}
          {d.log.slice(hTop, hTop + HISTORY_ROWS).map(c => (
            <Text maxLines={1}>
              <Text mono color="suggestion">{c.sha}</Text> {c.subject}
              <Text dimColor> · {c.author}, {ago(c.min)}</Text>
            </Text>
          ))}
        </Box>
      </Box>
    )
  })
}
