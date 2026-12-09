import {
  Button,
  gatewayActivationEpoch,
  type ProfileRoute,
} from '@hermes/plugin-sdk'
import { useRef, useState } from 'react'
import { useLayoutEffect } from './react-hooks'
import { requestAgent } from './rpc'

type Note = { id: string; title: string; body: string; url: string }
type Detail = Note & { truncated: boolean }
type Page = { success: true; items: Note[]; next_offset: number | null }
type Result =
  | Page
  | ({ success: true } & Detail)
  | { success: true; remote_organized_items: number }
  | { success: false; code: string }

export type OpenNote = (url: string) => Promise<boolean>

function safeNoteUrl(note: Detail) {
  try {
    const url = new URL(note.url)
    if (
      (url.protocol === 'https:' || url.protocol === 'http:') &&
      !url.username &&
      !url.password &&
      !url.search &&
      !url.hash &&
      /^[0-9a-f-]{36}$/i.test(note.id) &&
      url.pathname === `/notes/${note.id}`
    ) {
      return url.href
    }
  } catch {
    // Never open an invalid or untrusted note URL.
  }
  return undefined
}

export function CollectionBrowser({
  route,
  epoch,
  openNote,
}: {
  route: ProfileRoute
  epoch: number
  openNote?: OpenNote
}) {
  const active = useRef(false)
  const [page, setPage] = useState<Page | null>(null)
  const [offset, setOffset] = useState(0)
  const [detail, setDetail] = useState<Detail | null>(null)
  const [count, setCount] = useState<number | null>(null)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  useLayoutEffect(() => {
    active.current = true
    return () => {
      active.current = false
    }
  }, [])
  const current = () => active.current && epoch === gatewayActivationEpoch()

  async function run(
    method: 'list' | 'detail' | 'stats',
    params: Record<string, unknown>,
  ) {
    if (pending || !current()) return
    setPending(true)
    setError('')
    if (method === 'list') {
      setPage(null)
      setDetail(null)
    }
    if (method === 'detail') setDetail(null)
    if (method === 'stats') setCount(null)
    try {
      const result = await requestAgent<Result>(route, method, params, current)
      if (!result || !current()) return
      if (!result.success) {
        setError(
          result.code === 'unsupported_feature'
            ? 'This BrainBro server does not yet support collection browsing.'
            : result.code === 'recall_blocked'
              ? 'Recall is blocked. Ask the agent administrator to reconcile memory.'
              : 'Could not complete the request. Check the selected agent and connection.',
        )
      } else if ('items' in result) {
        setPage(result)
        setOffset(Number(params.offset ?? 0))
      } else if ('remote_organized_items' in result) {
        setCount(result.remote_organized_items)
      } else {
        setDetail(result)
      }
    } catch {
      if (current())
        setError('Collection browsing is unavailable on this agent.')
    } finally {
      setPending(false)
    }
  }

  async function open() {
    if (!detail || !openNote || !current()) return
    const url = safeNoteUrl(detail)
    if (!url) {
      setError('The note address could not be verified.')
      return
    }
    try {
      if (!(await openNote(url)) && current())
        setError('Could not open the note.')
    } catch {
      if (current()) setError('Could not open the note.')
    }
  }

  return (
    <section className="bb-notebook-state" aria-label="Browse collection">
      <h2>Collection</h2>
      <p>Browse saved notes without changing memory.</p>
      <div className="bb-notebook-diagnostic-actions">
        <Button
          type="button"
          variant="outline"
          disabled={pending}
          onClick={() => void run('list', { offset: 0, limit: 10 })}
        >
          Browse collection
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={pending}
          onClick={() => void run('stats', {})}
        >
          Load statistics
        </Button>
      </div>
      {count !== null ? (
        <p>Organized items on server: {count} (before local suppression)</p>
      ) : null}
      {pending ? <p role="status">Loading collection…</p> : null}
      {error ? <p role="alert">{error}</p> : null}
      {page ? (
        <>
          <ul className="bb-notebook-notes">
            {page.items.map((note) => (
              <li key={note.id} className="bb-notebook-note">
                <h3>{note.title || 'Untitled note'}</h3>
                <p className="bb-notebook-excerpt">{note.body}</p>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  disabled={pending}
                  onClick={() => void run('detail', { id: note.id })}
                >
                  Read full note
                </Button>
              </li>
            ))}
          </ul>
          {!page.items.length ? <p>No visible notes on this page.</p> : null}
          <div className="bb-notebook-diagnostic-actions">
            <Button
              type="button"
              variant="outline"
              disabled={pending || offset === 0}
              onClick={() =>
                void run('list', {
                  offset: Math.max(0, offset - 10),
                  limit: 10,
                })
              }
            >
              Previous page
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={pending || page.next_offset === null}
              onClick={() =>
                void run('list', { offset: page.next_offset, limit: 10 })
              }
            >
              Next page
            </Button>
          </div>
        </>
      ) : null}
      {detail ? (
        <article className="bb-notebook-note" aria-label="Note detail">
          <h3>{detail.title || 'Untitled note'}</h3>
          <p className="bb-notebook-excerpt">{detail.body}</p>
          {detail.truncated ? (
            <p>
              Note exceeds the display limit. Open BrainBro for the full text.
            </p>
          ) : null}
          {openNote ? (
            <Button type="button" variant="outline" onClick={() => void open()}>
              Open in BrainBro
            </Button>
          ) : null}
          <Button type="button" variant="ghost" onClick={() => setDetail(null)}>
            Close note
          </Button>
        </article>
      ) : null}
    </section>
  )
}
