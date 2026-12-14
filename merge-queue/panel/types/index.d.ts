export type QueueEntry = { name: string; branch: string; joinedMin: number; message: string }
export type MainCommit = { sha: string; subject: string; author: string; min: number }
export type QueueData = {
  me: string
  main: string
  limitMin: number
  total: number
  turnMin: number
  queue: QueueEntry[]
  log: MainCommit[]
  fetchedAt: number
}
export type ListTop = number

declare module 'claude-code' {
  interface PluginState {
    'merge-queue-panel': {
      data: Shaped<QueueData | null>
      error: string
      waitingTop: ListTop
      historyTop: ListTop
    }
  }
}
