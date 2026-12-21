import {
  Button,
  ConfirmDialog,
  gatewayActivationEpoch,
  type ProfileRoute,
} from '@hermes/plugin-sdk'
import { useId, useRef, useState } from 'react'
import { describeError } from './errors'
import { useLayoutEffect } from './react-hooks'
import { AgentRouteChanged, requestAgent } from './rpc'

type SyncStatus = {
  writes_enabled: boolean
  pending: number | null
  last_sync_error: string | null
  recall_blocked?: boolean
  migration_required?: boolean
  pending_head?: Operation | null
}

type ConnectionStatus = SyncStatus & {
  auth?: 'token' | 'oauth'
  connected: boolean
  reachable: boolean | null
  authenticated: boolean | null
  server_writable: boolean | null
  error_code?: string
  latency_ms?: number
}

type Operation = {
  sequence: number
  operation_id: string
  action: string
  target: string
  last_error: string | null
  age_seconds?: number | null
  attempt_count?: number | null
  last_attempt_seconds_ago?: number | null
  capture_retry_seconds?: number | null
  blocked_reason?: string | null
}
type QueuePage = {
  items: Operation[]
  next_offset: number | null
}
type DiagnosticsResult =
  | { success: true; status: ConnectionStatus }
  | { success: true; sync: SyncStatus; applied?: boolean }
  | ({ success: true } & QueuePage)
  | { success: false; code: string; error_code?: string }

type Action = 'status' | 'sync_status' | 'retry_sync' | 'queue_page'

const queueLimit = 20

function duration(seconds: number) {
  if (seconds < 60) return `${seconds}s`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m`
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`
}

function operationHistory(item: Operation) {
  const parts = []
  if (item.age_seconds != null)
    parts.push(`Queued ${duration(item.age_seconds)} ago`)
  if (item.attempt_count != null) parts.push(`Attempts: ${item.attempt_count}`)
  if (item.last_attempt_seconds_ago != null)
    parts.push(`Last attempt ${duration(item.last_attempt_seconds_ago)} ago`)
  if (item.capture_retry_seconds != null)
    parts.push(
      `Capture retry window: ${duration(item.capture_retry_seconds)} left`,
    )
  return parts.join(' · ')
}

function operationStatus(item: Operation, first: boolean) {
  if (item.blocked_reason)
    return describeError(item.blocked_reason, 'Administrator review required.')
  if (item.last_error) return describeError(item.last_error, 'Sync error')
  return first ? 'First in queue' : 'Waiting for earlier operations'
}

function blockedReason(sync: SyncStatus) {
  return sync.migration_required
    ? 'legacy_protocol'
    : sync.pending_head?.blocked_reason
}

function canRetry(
  connection: ConnectionStatus | null,
  sync: SyncStatus | null,
) {
  return (
    connection?.connected &&
    connection.server_writable &&
    sync?.writes_enabled &&
    (sync.pending ?? 0) > 0 &&
    !blockedReason(sync)
  )
}

function retryFeedback(sync: SyncStatus, applied?: boolean) {
  if (applied) return { error: false, text: 'One pending operation synced.' }
  if (sync.pending === 0) return { error: false, text: 'The queue is empty.' }
  return {
    error: true,
    text: 'No operation was applied. Inspect the first pending operation before retrying.',
  }
}

export function Diagnostics({
  route,
  epoch,
  label,
  visible,
}: {
  route: ProfileRoute
  epoch: number
  label: string
  visible: boolean
}) {
  const headingId = useId()
  const active = useRef(false)
  const [connection, setConnection] = useState<ConnectionStatus | null>(null)
  const [sync, setSync] = useState<SyncStatus | null>(null)
  const [pending, setPending] = useState<Action | null>(null)
  const [confirm, setConfirm] = useState(false)
  const [queuePage, setQueuePage] = useState<QueuePage | null>(null)
  const [queueOffset, setQueueOffset] = useState(0)
  const [feedback, setFeedback] = useState<{ error: boolean; text: string }>()

  useLayoutEffect(() => {
    active.current = true
    return () => {
      active.current = false
    }
  }, [])

  async function run(action: Action, offset = 0) {
    const current = () => active.current && epoch === gatewayActivationEpoch()
    if (pending || !current()) return
    setPending(action)
    setFeedback(undefined)
    if (action === 'status') setConnection(null)
    if (action !== 'queue_page') setQueuePage(null)
    try {
      const result = await requestAgent<DiagnosticsResult>(
        route,
        action,
        action === 'retry_sync'
          ? { confirm: true }
          : action === 'queue_page'
            ? { offset, limit: queueLimit }
            : {},
        current,
      )
      if (!result || !current()) return
      if (!result.success) {
        if (action === 'retry_sync') setConnection(null)
        setFeedback({
          error: true,
          text: describeError(
            result.error_code ?? result.code,
            'BrainBro couldn’t complete this action.',
          ),
        })
      } else if ('items' in result) {
        setQueuePage(result)
        setQueueOffset(offset)
      } else if ('status' in result) {
        setConnection(result.status)
        setSync(result.status)
      } else {
        setSync(result.sync)
        if (action === 'retry_sync') {
          setFeedback(retryFeedback(result.sync, result.applied))
        }
      }
    } catch (error) {
      if (!current()) return
      const text =
        error instanceof AgentRouteChanged
          ? describeError('profile_scope', 'Reload the agent list.')
          : 'Couldn’t reach BrainBro diagnostics. Check the gateway and make sure its BrainBro plugin is up to date.'
      setFeedback({ error: true, text })
    } finally {
      if (current()) setPending(null)
    }
  }

  return (
    <>
      <section className="bb-notebook-state" aria-labelledby={headingId}>
        <h2 id={headingId}>Agent status</h2>
        <p>
          Check the saved BrainBro configuration for <strong>{label}</strong>.
        </p>
        <DiagnosticSummary connection={connection} sync={sync} />
        <div className="bb-notebook-actions">
          <Button
            type="button"
            disabled={!!pending}
            onClick={() => void run('status')}
          >
            {pending === 'status' ? 'Testing connection…' : 'Test connection'}
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={!!pending}
            onClick={() => void run('sync_status')}
          >
            {pending === 'sync_status' ? 'Refreshing queue…' : 'Refresh queue'}
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={!!pending}
            onClick={() => void run('queue_page')}
          >
            {pending === 'queue_page'
              ? 'Inspecting queue…'
              : 'Inspect pending operations'}
          </Button>
          {canRetry(connection, sync) ? (
            <Button
              type="button"
              variant="outline"
              disabled={!!pending}
              onClick={() => setConfirm(true)}
            >
              Retry sync
            </Button>
          ) : null}
        </div>
        {feedback ? (
          <p role={feedback.error ? 'alert' : 'status'}>{feedback.text}</p>
        ) : null}
      </section>
      {queuePage ? (
        <PendingOperations
          page={queuePage}
          offset={queueOffset}
          busy={!!pending}
          onPage={(offset) => void run('queue_page', offset)}
        />
      ) : null}
      {confirm && visible ? (
        <ConfirmDialog
          open
          onClose={() => setConfirm(false)}
          onConfirm={() => run('retry_sync')}
          title="Retry the next pending operation?"
          description={`This sends one operation already queued for ${label} to BrainBro.`}
          confirmLabel="Retry one operation"
        />
      ) : null}
    </>
  )
}

function PendingOperations({
  page,
  offset,
  busy,
  onPage,
}: {
  page: QueuePage
  offset: number
  busy: boolean
  onPage: (offset: number) => void
}) {
  const headingId = useId()
  return (
    <section className="bb-notebook-state" aria-labelledby={headingId}>
      <h2 id={headingId}>Pending operations</h2>
      <p>
        Changes sync in order. A failed operation holds up later ones. Only
        metadata is shown.
      </p>
      {page.items.length ? (
        <ul className="bb-notebook-notes">
          {page.items.map((item, index) => (
            <li className="bb-notebook-note" key={item.operation_id}>
              <h3>
                #{item.sequence} · {item.action} · {item.target}
              </h3>
              <p>{operationStatus(item, offset + index === 0)}</p>
              <p>{operationHistory(item)}</p>
              <p>
                Operation ID: <code>{item.operation_id}</code>
              </p>
            </li>
          ))}
        </ul>
      ) : (
        <p>No pending operations.</p>
      )}
      <div className="bb-notebook-actions">
        <Button
          type="button"
          variant="outline"
          disabled={busy || offset === 0}
          onClick={() => onPage(Math.max(0, offset - queueLimit))}
        >
          Previous operations
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={busy || page.next_offset === null}
          onClick={() => onPage(page.next_offset ?? 0)}
        >
          Next operations
        </Button>
      </div>
    </section>
  )
}

function DiagnosticSummary({
  connection,
  sync,
}: {
  connection: ConnectionStatus | null
  sync: SyncStatus | null
}) {
  const connectionLabel = connection
    ? connection.connected
      ? 'Connected'
      : describeError(connection.error_code, 'Couldn’t verify the connection.')
    : 'Not tested'
  const permission =
    connection?.server_writable == null
      ? 'Unverified'
      : connection.server_writable
        ? 'Read and write'
        : 'Missing write permissions'

  return (
    <dl className="bb-notebook-metrics">
      <div>
        <dt>Connection</dt>
        <dd>{connectionLabel}</dd>
      </div>
      {connection?.auth ? (
        <div>
          <dt>Authentication</dt>
          <dd>{connection.auth === 'oauth' ? 'OAuth' : 'Personal token'}</dd>
        </div>
      ) : null}
      {connection?.latency_ms != null ? (
        <div>
          <dt>Connection latency</dt>
          <dd>{connection.latency_ms} ms</dd>
        </div>
      ) : null}
      {sync?.recall_blocked ? (
        <div>
          <dt>Memory recall</dt>
          <dd role="alert">Blocked — administrator reconciliation required</dd>
        </div>
      ) : null}
      <div>
        <dt>Collection permission</dt>
        <dd>{permission}</dd>
        {connection?.server_writable === false && sync?.writes_enabled ? (
          <dd>{describeError('read_only_token', permission)}</dd>
        ) : null}
      </div>
      <div>
        <dt>Profile mode</dt>
        <dd>
          {sync
            ? sync.writes_enabled
              ? 'Read and write'
              : 'Recall only'
            : 'Unknown'}
        </dd>
      </div>
      <QueueSummary sync={sync} />
    </dl>
  )
}

function QueueSummary({ sync }: { sync: SyncStatus | null }) {
  const lastError = sync?.last_sync_error
    ? describeError(
        sync.last_sync_error,
        'The last sync attempt did not complete.',
      )
    : 'None recorded'
  const head = sync?.pending_head
  const blocked = sync && blockedReason(sync)
  return (
    <>
      <div>
        <dt>Pending operations</dt>
        <dd>{sync ? (sync.pending ?? 'Queue unavailable') : 'Unknown'}</dd>
      </div>
      <div>
        <dt>Last sync error</dt>
        <dd>{sync ? lastError : 'Unknown'}</dd>
      </div>
      {head ? (
        <div>
          <dt>First in queue</dt>
          <dd>
            #{head.sequence} · {head.action} · {head.target}
          </dd>
          <dd>{operationHistory(head)}</dd>
        </div>
      ) : null}
      {blocked ? (
        <div>
          <dt>Sync blocked</dt>
          <dd role="alert">
            {describeError(blocked, 'Administrator review required.')}
          </dd>
        </div>
      ) : sync?.pending && !sync.writes_enabled ? (
        <div>
          <dt>Sync paused</dt>
          <dd>Pending writes stay local in recall-only mode.</dd>
        </div>
      ) : null}
    </>
  )
}
