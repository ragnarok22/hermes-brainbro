import {
  Button,
  ConfirmDialog,
  gatewayActivationEpoch,
  type ProfileRoute,
} from '@hermes/plugin-sdk'
import { useId, useLayoutEffect, useRef, useState } from 'react'
import { AgentRouteChanged, requestAgent } from './rpc'

type SyncStatus = {
  writes_enabled: boolean
  pending: number | null
  last_sync_error: string | null
}

type ConnectionStatus = SyncStatus & {
  connected: boolean
  reachable: boolean | null
  authenticated: boolean | null
  server_writable: boolean | null
  error_code?: string
}

type DiagnosticsResult =
  | { success: true; status: ConnectionStatus }
  | { success: true; sync: SyncStatus; applied?: boolean }
  | { success: false; code: string }

type Action = 'status' | 'sync_status' | 'retry_sync'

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
}

function describeError(code: string | undefined, fallback: string) {
  return code && Object.hasOwn(errors, code) ? errors[code] : fallback
}

export function Diagnostics({
  route,
  epoch,
  label,
}: {
  route: ProfileRoute
  epoch: number
  label: string
}) {
  const headingId = useId()
  const active = useRef(false)
  const [connection, setConnection] = useState<ConnectionStatus | null>(null)
  const [sync, setSync] = useState<SyncStatus | null>(null)
  const [pending, setPending] = useState<Action | null>(null)
  const [confirm, setConfirm] = useState(false)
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

  async function run(action: Action) {
    const current = () => active.current && epoch === gatewayActivationEpoch()
    if (pending || !current()) return
    setPending(action)
    setFeedback(undefined)
    if (action === 'status') setConnection(null)
    try {
      const result = await requestAgent<DiagnosticsResult>(
        route,
        action,
        action === 'retry_sync' ? { confirm: true } : {},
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
              : 'No operation was applied. Check the queue below.',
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
    <div className="bb-notebook-page bb-notebook-diagnostics">
      <section className="bb-notebook-state" aria-labelledby={headingId}>
        <h2 id={headingId}>Connection and sync</h2>
        <p>
          Check the saved BrainBro configuration for <strong>{label}</strong>.
        </p>
        <DiagnosticSummary connection={connection} sync={sync} />
        <div className="bb-notebook-diagnostic-actions">
          <Button
            type="button"
            variant="outline"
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
      {confirm ? (
        <ConfirmDialog
          open
          onClose={() => setConfirm(false)}
          onConfirm={() => run('retry_sync')}
          title="Retry the next pending operation?"
          description={`This sends one operation already queued for ${label} to BrainBro.`}
          confirmLabel="Retry one operation"
        />
      ) : null}
    </div>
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
    <dl className="bb-notebook-diagnostic-summary">
      <div>
        <dt>Connection</dt>
        <dd>{connectionLabel}</dd>
      </div>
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
