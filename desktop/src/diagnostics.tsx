import {
  Button,
  ConfirmDialog,
  gatewayActivationEpoch,
  type ProfileRoute,
} from '@hermes/plugin-sdk'
import { useId, useRef, useState } from 'react'
import { useLayoutEffect } from './react-hooks'
import { AgentRouteChanged, requestAgent } from './rpc'

type SyncStatus = {
  writes_enabled: boolean
  pending: number | null
  last_sync_error: string | null
  recall_blocked?: boolean
}

type ConnectionStatus = SyncStatus & {
  connected: boolean
  reachable: boolean | null
  authenticated: boolean | null
  server_writable: boolean | null
  error_code?: string
  latency_ms?: number
}

type QueuePage = {
  items: {
    sequence: number
    operation_id: string
    action: string
    target: string
    last_error: string | null
  }[]
  next_offset: number | null
}
type DiagnosticsResult =
  | { success: true; status: ConnectionStatus }
  | { success: true; sync: SyncStatus; applied?: boolean }
  | ({ success: true } & QueuePage)
  | { success: false; code: string }

type Action = 'status' | 'sync_status' | 'retry_sync' | 'queue_page'

const errors: Record<string, string> = {
  profile_scope:
    'Could not verify this agent. Reload the agent list and try again.',
  configuration:
    'Configure BrainBro under this agent’s Memory settings, save, and test again.',
  local_state_unavailable: 'The agent’s local BrainBro queue is unavailable.',
  connection_unverified:
    'Test the connection and check collection access before retrying.',
  recall_only: 'This agent is set to recall only.',
  read_only_token: 'The collection token is read only.',
  configuration_changed:
    'BrainBro’s saved settings changed. Test the connection again.',
  connection_failed: 'Could not connect to BrainBro.',
  authentication_rejected: 'BrainBro rejected the token.',
  access_denied: 'Access to BrainBro was denied.',
  server_error: 'BrainBro returned a server error.',
  tool_refused: 'BrainBro refused the operation for this collection.',
  collection_mismatch: 'BrainBro returned a different collection.',
  invalid_response: 'BrainBro returned an unsupported response.',
  recall_blocked: 'Recall is blocked until an administrator reconciles memory.',
}
const queueLimit = 20

function describeError(code: string | undefined, fallback: string) {
  return code && Object.hasOwn(errors, code) ? errors[code] : fallback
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
  const canRetry =
    connection?.connected &&
    connection.server_writable &&
    sync?.writes_enabled &&
    sync.pending !== null &&
    sync.pending > 0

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
            result.code,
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
          setFeedback({
            error: false,
            text: result.applied
              ? 'One pending operation synced.'
              : 'No operation was applied. Inspect the queue for details.',
          })
        }
      }
    } catch (error) {
      if (!current()) return
      const text =
        error instanceof AgentRouteChanged
          ? errors.profile_scope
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
          {canRetry ? (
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
      <p>Operation metadata only; note content is never shown here.</p>
      {page.items.length ? (
        <ul className="bb-notebook-notes">
          {page.items.map((item) => (
            <li className="bb-notebook-note" key={item.operation_id}>
              <h3>
                #{item.sequence} · {item.action} · {item.target}
              </h3>
              <p>
                {item.last_error
                  ? describeError(item.last_error, 'Sync error')
                  : 'Pending'}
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
        : 'Read only'
  const lastError = sync?.last_sync_error
    ? describeError(
        sync.last_sync_error,
        'The last sync attempt did not complete.',
      )
    : 'None recorded'

  return (
    <dl className="bb-notebook-metrics">
      <div>
        <dt>Connection</dt>
        <dd>{connectionLabel}</dd>
      </div>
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
      <div>
        <dt>Pending operations</dt>
        <dd>{sync ? (sync.pending ?? 'Queue unavailable') : 'Unknown'}</dd>
      </div>
      <div>
        <dt>Last sync error</dt>
        <dd>{sync ? lastError : 'Unknown'}</dd>
      </div>
    </dl>
  )
}
