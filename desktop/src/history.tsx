import { Button, Codicon, type ProfileRoute } from '@hermes/plugin-sdk'
import { useState } from 'react'
import { describeError } from './errors'
import { requestAgent } from './rpc'

type Snapshot = { id: string; title: string; body: string; truncated: boolean }
type Summary = {
  id: string
  title: string
  saved_at: string
  by: string
  via: string
  restored_from?: string
}
type Revision = Summary & Snapshot & { note_id: string }
type Page = { revisions: Summary[]; next_offset: number | null; total: number }
type Result =
  ({ success: true } & (Page | Revision)) | { success: false; code: string }
const limit = 5

function Attribution({ row }: { row: Summary }) {
  return (
    <small>
      <time dateTime={row.saved_at}>
        {new Date(row.saved_at).toLocaleString()}
      </time>
      {' · '}
      {row.by} via {row.via}
      {row.restored_from ? ' · Restored' : ''}
    </small>
  )
}

function Version({ label, note }: { label: string; note: Snapshot }) {
  return (
    <section aria-label={label}>
      <small>{label}</small>
      <h4>{note.title || 'Untitled note'}</h4>
      <p className="bb-notebook-excerpt">{note.body}</p>
      {note.truncated ? (
        <small>Text truncated. Open BrainBro for the full version.</small>
      ) : null}
    </section>
  )
}

export function History({
  note,
  route,
  current,
}: {
  note: Snapshot
  route: ProfileRoute
  current: () => boolean
}) {
  const [page, setPage] = useState<(Page & { offset: number }) | null>(null)
  const [revision, setRevision] = useState<Revision | null>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  async function load(offset: number, id?: string) {
    if (pending || !current()) return
    setPending(true)
    setError('')
    setRevision(null)
    const unavailable =
      'Could not load note history. Reopen the note and check access.'
    try {
      const result = await requestAgent<Result>(
        route,
        id ? 'revision' : 'revisions',
        id ? { id: note.id, revision_id: id } : { id: note.id, offset, limit },
        current,
      )
      if (!current() || !result) return
      if (!result.success) {
        setPage(null)
        setError(describeError(result.code, unavailable))
      } else if (!id && 'revisions' in result) {
        setPage({ ...result, offset })
      } else if (
        'note_id' in result &&
        result.note_id === note.id &&
        result.id === id
      ) {
        setRevision(result)
      } else setError(unavailable)
    } catch {
      if (current()) setError(unavailable)
    } finally {
      if (current()) setPending(false)
    }
  }

  return (
    <section className="bb-history" aria-label="Note history">
      <Button
        type="button"
        variant="ghost"
        aria-expanded={!!page}
        disabled={pending}
        onClick={() => {
          if (!page) return void load(0)
          setPage(null)
          setRevision(null)
          setError('')
        }}
      >
        <Codicon name="history" size={15} />
        {page ? 'Hide history' : 'View history'}
      </Button>
      {pending ? <p role="status">Loading history…</p> : null}
      {error ? <p role="alert">{error}</p> : null}
      {page ? (
        <>
          <ol>
            {page.revisions.map((row) => (
              <li key={row.id}>
                <button
                  type="button"
                  disabled={pending}
                  aria-pressed={row.id === revision?.id}
                  onClick={() => void load(page.offset, row.id)}
                >
                  <strong>{row.title || 'Untitled note'}</strong>
                  <Attribution row={row} />
                </button>
              </li>
            ))}
          </ol>
          {!page.revisions.length ? <p>No revisions on this page.</p> : null}
          {page.offset || page.next_offset !== null ? (
            <div className="bb-notebook-actions">
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={pending || !page.offset}
                onClick={() => void load(Math.max(0, page.offset - limit))}
              >
                Newer revisions
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={pending || page.next_offset === null}
                onClick={() =>
                  page.next_offset !== null && void load(page.next_offset)
                }
              >
                Older revisions
              </Button>
              <small>{page.total} revisions</small>
            </div>
          ) : null}
          {revision ? (
            <section aria-label="Compare versions">
              <Attribution row={revision} />
              {revision.title === note.title &&
              revision.body === note.body &&
              !revision.truncated &&
              !note.truncated ? (
                <p>Matches the note as opened.</p>
              ) : (
                <div className="bb-comparison">
                  <Version label="Selected revision" note={revision} />
                  <Version label="Note as opened" note={note} />
                </div>
              )}
              <p className="bb-notebook-hint">
                To restore a revision, open the note in BrainBro.
              </p>
            </section>
          ) : null}
        </>
      ) : null}
    </section>
  )
}
