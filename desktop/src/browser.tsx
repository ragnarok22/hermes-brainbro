import {
  Button,
  ConfirmDialog,
  gatewayActivationEpoch,
  Input,
  type ProfileRoute,
} from '@hermes/plugin-sdk'
import { type FormEvent, useId, useRef, useState } from 'react'
import { useLayoutEffect } from './react-hooks'
import { requestAgent } from './rpc'

type Note = { id: string; title: string; body: string; url: string }
type Detail = Note & {
  truncated: boolean
  version: string | null
  collections: string[]
  editable: boolean
}
type Collection = {
  id: string
  name: string
  kind: string
  parent: string | null
  item_count: number
}
type Action =
  | 'create_collection'
  | 'create_note'
  | 'edit_note'
  | 'organize_note'
  | 'archive_note'
type Catalog = {
  success: true
  collections: Collection[]
  default_collection_id: string
  capabilities: Record<Action, boolean>
}
type Page = { success: true; items: Note[]; next_offset: number | null }
type Result =
  | Page
  | ({ success: true } & Detail)
  | { success: true; remote_organized_items: number }
  | Catalog
  | { success: false; code: string }
type ReadMethod = 'list' | 'detail' | 'stats' | 'collections'
type ReadSuccess = Extract<Result, { success: true }>
type MutationResult =
  | { success: true; id: string }
  | { success: false; code: string }
type Editor = {
  type: 'new' | 'edit'
  title: string
  body: string
  destination: string
  operationId: string
  started: number
}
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

function collectionLabel(collection: Collection, collections: Collection[]) {
  const names = [collection.name]
  let parent = collection.parent
  const seen = new Set([collection.id])
  while (parent && !seen.has(parent)) {
    seen.add(parent)
    const item = collections.find((candidate) => candidate.id === parent)
    if (!item) break
    names.unshift(item.name)
    parent = item.parent
  }
  return names.join(' / ')
}

function CollectionOptions({ catalog }: { catalog: Catalog }) {
  return (
    <>
      {catalog.collections.map((collection) => (
        <option key={collection.id} value={collection.id}>
          {collectionLabel(collection, catalog.collections)}
          {collection.id === catalog.default_collection_id ? ' (default)' : ''}
        </option>
      ))}
    </>
  )
}

function readFailure(code: string) {
  switch (code) {
    case 'unsupported_feature':
      return 'This BrainBro server does not yet support collection browsing.'
    case 'recall_blocked':
      return 'Recall is blocked. Ask the agent administrator to reconcile memory.'
    default:
      return failure(code)
  }
}

function failure(code: string) {
  switch (code) {
    case 'version_conflict':
    case 'tool_refused':
      return 'BrainBro refused the action. Reload the note or collection and check for changes before trying again.'
    case 'permission_denied':
    case 'recall_only':
      return 'This agent does not have permission to make that change.'
    case 'recall_blocked':
    case 'reconciliation_required':
      return 'Recall is blocked or the note requires reconciliation. Check the agent’s memory state.'
    case 'configuration_changed':
      return 'The agent configuration changed. Reload the agent before continuing.'
    case 'collection_mismatch':
      return 'The collection is no longer accessible. Reload collections.'
    default:
      return 'Could not verify the request. Check BrainBro before retrying.'
  }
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
  const collectionNameId = useId()
  const noteTitleId = useId()
  const active = useRef(false)
  const busy = useRef(false)
  const [page, setPage] = useState<Page | null>(null)
  const [offset, setOffset] = useState(0)
  const [detail, setDetail] = useState<Detail | null>(null)
  const [count, setCount] = useState<number | null>(null)
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [selected, setSelected] = useState('')
  const [editor, setEditor] = useState<Editor | null>(null)
  const [collectionName, setCollectionName] = useState('')
  const [collectionKind, setCollectionKind] = useState('resource')
  const [organizeTo, setOrganizeTo] = useState('')
  const [archiveOpen, setArchiveOpen] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [pending, setPending] = useState(false)
  useLayoutEffect(() => {
    active.current = true
    return () => {
      active.current = false
    }
  }, [])
  const current = () => active.current && epoch === gatewayActivationEpoch()
  const can = (action: Action) => catalog?.capabilities[action] === true
  const paramsFor = (params: Record<string, unknown>) =>
    selected ? { ...params, collection_id: selected } : params

  function clearNotes() {
    setPage(null)
    setDetail(null)
    setCount(null)
    setOffset(0)
    setEditor(null)
    setOrganizeTo('')
    setArchiveOpen(false)
  }

  function acceptCatalog(next: Catalog) {
    setCatalog(next)
    setSelected((previous) =>
      next.collections.some((collection) => collection.id === previous)
        ? previous
        : next.default_collection_id,
    )
  }

  function prepareRead(method: ReadMethod) {
    switch (method) {
      case 'collections':
        setCatalog(null)
        clearNotes()
        return
      case 'list':
        setPage(null)
        setDetail(null)
        setEditor(null)
        return
      case 'detail':
        setDetail(null)
        setEditor(null)
        setOrganizeTo('')
        return
      case 'stats':
        setCount(null)
    }
  }

  function applyReadResult(
    method: ReadMethod,
    result: ReadSuccess,
    params: Record<string, unknown>,
  ) {
    switch (method) {
      case 'collections':
        if (!('capabilities' in result)) return
        acceptCatalog(result)
        return
      case 'list':
        if (!('items' in result)) return
        setPage(result)
        setOffset(Number(params.offset ?? 0))
        return
      case 'stats':
        if (!('remote_organized_items' in result)) return
        setCount(result.remote_organized_items)
        return
      case 'detail':
        if (!('body' in result)) return
        setDetail(result)
    }
  }

  async function run(method: ReadMethod, params: Record<string, unknown>) {
    if (busy.current || !current()) return
    busy.current = true
    setPending(true)
    setError('')
    setNotice('')
    prepareRead(method)
    try {
      const result = await requestAgent<Result>(route, method, params, current)
      if (!result || !current()) return
      if (!result.success) {
        setError(readFailure(result.code))
        return
      }
      applyReadResult(method, result, params)
    } catch {
      if (current())
        setError('Collection browsing is unavailable on this agent.')
    } finally {
      busy.current = false
      if (active.current) setPending(false)
    }
  }

  async function refreshCatalogAfterWrite() {
    // A refresh failure must not turn an acknowledged write into a failure.
    try {
      const next = await requestAgent<Catalog | { success: false }>(
        route,
        'collections',
        {},
        current,
      )
      if (!current()) return
      if (!next?.success) {
        setCatalog(null)
        return
      }
      acceptCatalog(next)
    } catch {
      if (current()) setCatalog(null)
    }
  }

  async function mutate(action: Action, params: Record<string, unknown>) {
    if (!can(action) || busy.current || !current()) return false
    busy.current = true
    setPending(true)
    setError('')
    setNotice('')
    try {
      const result = await requestAgent<MutationResult>(
        route,
        'manage',
        { action, ...params },
        current,
      )
      if (!result || !current()) return false
      if (!result.success) {
        setError(failure(result.code))
        return false
      }
      clearNotes()
      setCollectionName('')
      setNotice(action === 'archive_note' ? 'Note archived.' : 'Changes saved.')
      await refreshCatalogAfterWrite()
      return true
    } catch {
      if (current())
        setError(
          'The action could not be verified. Check BrainBro before retrying.',
        )
      return false
    } finally {
      busy.current = false
      if (active.current) setPending(false)
    }
  }

  function newNote() {
    if (!selected || !can('create_note')) return
    setDetail(null)
    setEditor({
      type: 'new',
      title: '',
      body: '',
      destination: selected,
      operationId: crypto.randomUUID(),
      started: Date.now(),
    })
  }

  function editNote() {
    if (!detail?.editable || !detail.version || !can('edit_note')) return
    setEditor({
      type: 'edit',
      title: detail.title,
      body: detail.body,
      destination: '',
      operationId: '',
      started: 0,
    })
  }

  function saveNewNote(draft: Editor) {
    if (!draft.body.trim() || !draft.destination) return
    const now = Date.now()
    if (now < draft.started || now - draft.started >= 23 * 60 * 60 * 1000) {
      setError(
        'The capture retry window expired. Check BrainBro before creating a new draft.',
      )
      return
    }
    void mutate('create_note', {
      title: draft.title,
      body: draft.body,
      collection_id: draft.destination,
      operation_id: draft.operationId,
    })
  }

  function saveExistingNote(draft: Editor) {
    if (!detail?.version || !detail.editable) return
    void mutate('edit_note', {
      id: detail.id,
      version: detail.version,
      title: draft.title,
      body: draft.body,
    })
  }

  function saveNote(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!editor?.title.trim()) return
    switch (editor.type) {
      case 'new':
        saveNewNote(editor)
        return
      case 'edit':
        saveExistingNote(editor)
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

  function renderNoteActions() {
    if (!detail?.editable || !detail.version || !catalog) return null
    return (
      <>
        {can('edit_note') ? (
          <Button
            type="button"
            variant="outline"
            disabled={pending || !!editor}
            onClick={editNote}
          >
            Edit note
          </Button>
        ) : null}
        {can('organize_note') ? (
          <div className="bb-notebook-editor">
            <label className="bb-notebook-picker">
              <span>Add to collection</span>
              <select
                value={organizeTo}
                disabled={pending}
                onChange={(event) => setOrganizeTo(event.target.value)}
              >
                <option value="">Choose collection</option>
                {catalog.collections
                  .filter((item) => !detail.collections.includes(item.id))
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {collectionLabel(item, catalog.collections)}
                    </option>
                  ))}
              </select>
            </label>
            <Button
              type="button"
              disabled={pending || !organizeTo}
              onClick={() =>
                void mutate('organize_note', {
                  id: detail.id,
                  version: detail.version,
                  collection_id: organizeTo,
                })
              }
            >
              Add to collection
            </Button>
          </div>
        ) : null}
        {can('archive_note') ? (
          <Button
            type="button"
            variant="outline"
            disabled={pending}
            onClick={() => setArchiveOpen(true)}
          >
            Archive note
          </Button>
        ) : null}
        {archiveOpen ? (
          <ConfirmDialog
            open={archiveOpen}
            title="Archive this note?"
            description="The note will leave its collections. This does not delete Hermes native memory."
            confirmLabel="Archive"
            onClose={() => setArchiveOpen(false)}
            onConfirm={async () => {
              await mutate('archive_note', {
                id: detail.id,
                version: detail.version,
                confirm: true,
              })
              setArchiveOpen(false)
            }}
          />
        ) : null}
      </>
    )
  }

  function renderDetail() {
    if (!detail) return null
    return (
      <article className="bb-notebook-note" aria-label="Note detail">
        <h3>{detail.title || 'Untitled note'}</h3>
        <p className="bb-notebook-excerpt">{detail.body}</p>
        {detail.truncated ? (
          <p>
            Note exceeds the display limit. Open BrainBro for the full text.
          </p>
        ) : null}
        {renderNoteActions()}
        {openNote ? (
          <Button type="button" variant="outline" onClick={() => void open()}>
            Open in BrainBro
          </Button>
        ) : null}
        <Button
          type="button"
          variant="ghost"
          disabled={pending}
          onClick={() => {
            setDetail(null)
            setEditor(null)
          }}
        >
          Close note
        </Button>
      </article>
    )
  }

  function renderCollectionControls() {
    if (!catalog) return null
    return (
      <>
        <label className="bb-notebook-picker bb-notebook-field">
          <span>Collection</span>
          <select
            value={selected}
            disabled={pending}
            onChange={(event) => {
              setSelected(event.target.value)
              clearNotes()
              setError('')
              setNotice('')
            }}
          >
            <CollectionOptions catalog={catalog} />
          </select>
        </label>
        <p>Manual changes affect BrainBro notes, not Hermes native memory.</p>
        {!Object.values(catalog.capabilities).some(Boolean) ? (
          <p>
            This agent is read only. Enable read-write and check its token to
            manage notes.
          </p>
        ) : null}
        {can('create_note') ? (
          <Button
            type="button"
            disabled={pending || !selected}
            onClick={newNote}
          >
            New note
          </Button>
        ) : null}
        {can('create_collection') ? (
          <form
            className="bb-notebook-editor"
            onSubmit={(event) => {
              event.preventDefault()
              if (collectionName.trim() && selected)
                void mutate('create_collection', {
                  parent_id: selected,
                  name: collectionName,
                  kind: collectionKind,
                })
            }}
          >
            <h3>New subcollection</h3>
            <label htmlFor={collectionNameId}>
              Collection name
              <Input
                id={collectionNameId}
                value={collectionName}
                onChange={(event) => setCollectionName(event.target.value)}
                required
                maxLength={120}
                disabled={pending}
              />
            </label>
            <label className="bb-notebook-picker">
              <span>Collection type</span>
              <select
                value={collectionKind}
                onChange={(event) => setCollectionKind(event.target.value)}
                disabled={pending}
              >
                <option value="resource">Resource</option>
                <option value="project">Project</option>
                <option value="area">Area</option>
              </select>
            </label>
            <Button
              type="submit"
              disabled={pending || !selected || !collectionName.trim()}
            >
              Create collection
            </Button>
          </form>
        ) : null}
      </>
    )
  }

  function renderEditor() {
    if (!editor || !catalog) return null
    return (
      <form className="bb-notebook-editor" onSubmit={saveNote}>
        <h3>{editor.type === 'new' ? 'New note' : 'Edit note'}</h3>
        {editor.type === 'new' ? (
          <label className="bb-notebook-picker">
            <span>Save to collection</span>
            <select
              value={editor.destination}
              disabled={pending}
              onChange={(event) =>
                setEditor({ ...editor, destination: event.target.value })
              }
            >
              <CollectionOptions catalog={catalog} />
            </select>
          </label>
        ) : null}
        <label htmlFor={noteTitleId}>
          Note title
          <Input
            id={noteTitleId}
            required
            maxLength={500}
            value={editor.title}
            disabled={pending}
            onChange={(event) =>
              setEditor({ ...editor, title: event.target.value })
            }
          />
        </label>
        <label>
          Note body (Markdown)
          <textarea
            rows={8}
            maxLength={100000}
            required={editor.type === 'new'}
            value={editor.body}
            disabled={pending}
            onChange={(event) =>
              setEditor({ ...editor, body: event.target.value })
            }
          />
        </label>
        <div className="bb-notebook-diagnostic-actions">
          <Button type="submit" disabled={pending || !editor.title.trim()}>
            Save note
          </Button>
          <Button
            type="button"
            variant="ghost"
            disabled={pending}
            onClick={() => setEditor(null)}
          >
            Cancel
          </Button>
        </div>
      </form>
    )
  }

  function renderPage() {
    if (!page) return null
    return (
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
              void run(
                'list',
                paramsFor({
                  offset: Math.max(0, offset - 10),
                  limit: 10,
                }),
              )
            }
          >
            Previous page
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={pending || page.next_offset === null}
            onClick={() =>
              void run(
                'list',
                paramsFor({ offset: page.next_offset, limit: 10 }),
              )
            }
          >
            Next page
          </Button>
        </div>
      </>
    )
  }

  return (
    <section className="bb-notebook-state" aria-label="Browse collection">
      <h2>Collections and notes</h2>
      <p>Browse collections or manage notes when the agent allows writes.</p>
      <div className="bb-notebook-diagnostic-actions">
        <Button
          type="button"
          variant="outline"
          disabled={pending}
          onClick={() => void run('collections', {})}
        >
          {catalog ? 'Reload collections' : 'Load collections'}
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={pending}
          onClick={() => void run('list', paramsFor({ offset: 0, limit: 10 }))}
        >
          Browse collection
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={pending}
          onClick={() => void run('stats', paramsFor({}))}
        >
          Load statistics
        </Button>
      </div>
      {renderCollectionControls()}
      {count !== null ? (
        <p>Organized items on server: {count} (before local suppression)</p>
      ) : null}
      {pending ? <p role="status">Loading collection…</p> : null}
      {error ? <p role="alert">{error}</p> : null}
      {notice ? <p role="status">{notice}</p> : null}
      {renderEditor()}
      {renderPage()}
      {renderDetail()}
    </section>
  )
}
