import {
  Button,
  Codicon,
  ConfirmDialog,
  gatewayActivationEpoch,
  Input,
  type ProfileRoute,
} from '@hermes/plugin-sdk'
import { type FormEvent, useId, useRef, useState } from 'react'
import { Attachments, type FileInfo } from './attachments'
import { type Collection, CollectionTree } from './collection-tree'
import { describeError } from './errors'
import { History } from './history'
import { useLayoutEffect } from './react-hooks'
import { requestAgent } from './rpc'

type Note = { id: string; title: string; body: string; url: string }
type Detail = Note & {
  truncated: boolean
  version: string | null
  collections: string[]
  editable: boolean
  history_available?: boolean
}
type Action =
  | 'create_collection'
  | 'create_note'
  | 'import_file'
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
  | ({ success: true; markdown?: string } & FileInfo)
  | { success: false; code: string; during_import?: boolean }
type Editor = {
  type: 'new' | 'edit'
  title: string
  body: string
  fileUrl: string
  destination: string
  operationId: string
  started: number
}
export type OpenNote = (url: string) => Promise<boolean>

// Check before routing to a remote agent. The agent validates the URL again.
const privateParam =
  /^(?:xamz|xgoog)|^(?:key|code|pass|sas)$|(?:token|apikey|accesskey|authkey|secretkey|keyid|keypairid|googleaccessid|secret|password|passwd|pwd|authorization|auth|credential|signature|sig|jwt|session|sessionid|policy|expires|hmac|bearer)$/

function publicFileUrl(url: string) {
  try {
    const parsed = new URL(url)
    if (
      !['http:', 'https:'].includes(parsed.protocol) ||
      parsed.username ||
      parsed.password ||
      /[#\\\s]/.test(url)
    )
      return false
    let query = parsed.search.slice(1)
    for (let i = 0; i < 3; i++) {
      if (/:\/\/[^/?#]*@/.test(query)) return false
      for (const field of query.split(/[?&;]/)) {
        const key = field
          .split('=', 1)[0]
          .toLowerCase()
          .replace(/[^a-z0-9]/g, '')
        if (privateParam.test(key)) return false
      }
      const decoded = decodeURIComponent(query.replace(/\+/g, ' '))
      if (decoded === query) return true
      query = decoded
    }
  } catch {
    return false
  }
  return false
}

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
    case 'timeout':
    case 'connection_failed':
    case 'server_error':
      return describeError(code, 'Could not load the notebook.')
    default:
      return failure(code)
  }
}

function failure(code: string) {
  switch (code) {
    case 'timeout':
    case 'connection_failed':
    case 'server_error':
      return `${describeError(code, 'The request failed.')} Check BrainBro for changes before retrying.`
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
      return describeError(
        code,
        'Could not verify the request. Check BrainBro before retrying.',
      )
  }
}

function importFailure(code: string) {
  switch (code) {
    case 'invalid_arguments':
      return 'Use a public HTTP(S) file URL without credentials, signed parameters or a fragment.'
    case 'timeout':
      return 'File import timed out. Check BrainBro before retrying. For slow downloads, increase the file import timeout.'
    case 'permission_denied':
      return 'File import requires BrainBro 1.4+ and Capture permission. Reload collections.'
    case 'tool_refused':
      return 'BrainBro could not import the file. Check the direct link, file size and available storage.'
    default:
      return failure(code)
  }
}

export function CollectionBrowser({
  route,
  epoch,
  openNote,
  visible,
}: {
  route: ProfileRoute
  epoch: number
  openNote?: OpenNote
  visible: boolean
}) {
  const collectionNameId = useId()
  const noteTitleId = useId()
  const fileUrlId = useId()
  const inspectorId = useId()
  const active = useRef(false)
  const busy = useRef(false)
  const inspector = useRef<HTMLElement>(null)
  const [page, setPage] = useState<Page | null>(null)
  const [offset, setOffset] = useState(0)
  const [detail, setDetail] = useState<Detail | null>(null)
  const [count, setCount] = useState<number | null>(null)
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [selected, setSelected] = useState('')
  const [editor, setEditor] = useState<Editor | null>(null)
  const [imports, setImports] = useState(() => new Map<string, FileInfo>())
  const [collectionName, setCollectionName] = useState('')
  const [collectionKind, setCollectionKind] = useState('resource')
  const [organizeTo, setOrganizeTo] = useState('')
  const [archiveOpen, setArchiveOpen] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [pending, setPending] = useState(false)
  const editorType = editor?.type
  const hasFileUrl = !!editor?.fileUrl.trim()
  useLayoutEffect(() => {
    active.current = true
    return () => {
      active.current = false
    }
  }, [])

  useLayoutEffect(() => {
    const pane = inspector.current
    if (!pane || pane.closest('[hidden]')) return
    pane.focus({ preventScroll: true })
    pane.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  }, [detail, editorType])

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

  function cancelDraft() {
    setEditor(null)
    setNotice('')
    setError('')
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
        setError(
          action === 'import_file' && result.during_import === false
            ? readFailure(result.code)
            : action === 'import_file'
              ? importFailure(result.code)
              : failure(result.code),
        )
        return false
      }
      if (action === 'import_file') {
        if (
          !editor ||
          typeof result.markdown !== 'string' ||
          !result.markdown
        ) {
          setError('Could not verify the attachment. Check BrainBro.')
          return false
        }
        const body = editor.body
          ? `${editor.body}\n\n${result.markdown}`
          : result.markdown
        if (body.length > 100000) {
          setError(
            'File imported. Shorten the note and import again to fit the link.',
          )
          return false
        }
        const { id, kind, filename, size } = result
        setImports((previous) => {
          const next = new Map(previous)
          next.delete(id)
          next.set(id, { id, kind, filename, size })
          const oldest = next.keys().next()
          if (next.size > 50 && !oldest.done) next.delete(oldest.value)
          return next
        })
        setEditor({ ...editor, body, fileUrl: '' })
        setNotice('File imported into the draft. Save the note to keep it.')
        return true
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
      fileUrl: '',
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
      fileUrl: '',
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
    if (!editor?.title.trim() || hasFileUrl) return
    switch (editor.type) {
      case 'new':
        saveNewNote(editor)
        return
      case 'edit':
        saveExistingNote(editor)
    }
  }

  function importFile() {
    const url = editor?.fileUrl.trim()
    if (!url) return
    if (!publicFileUrl(url)) {
      setNotice('')
      setError(importFailure('invalid_arguments'))
      return
    }
    void mutate('import_file', { url })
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
        {can('organize_note') ? (
          <details className="bb-notebook-disclosure">
            <summary>Add to collection</summary>
            <div className="bb-notebook-editor">
              <label className="bb-notebook-picker">
                <span>Destination</span>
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
          </details>
        ) : null}
        {archiveOpen && visible ? (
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
        <Attachments
          body={detail.body}
          imports={imports}
          open={openNote ? open : undefined}
        />
        {detail.truncated ? (
          <p>
            Note exceeds the display limit. Open BrainBro for the full text.
          </p>
        ) : null}
        <div className="bb-notebook-actions">
          {detail.editable && detail.version && can('edit_note') ? (
            <Button
              type="button"
              variant="outline"
              disabled={pending || !!editor}
              onClick={editNote}
            >
              Edit note
            </Button>
          ) : null}
          {openNote ? (
            <Button type="button" variant="outline" onClick={() => void open()}>
              Open in BrainBro
            </Button>
          ) : null}
          {detail.editable && detail.version && can('archive_note') ? (
            <Button
              type="button"
              variant="outline"
              disabled={pending}
              onClick={() => setArchiveOpen(true)}
            >
              Archive note
            </Button>
          ) : null}
          <Button
            type="button"
            variant="ghost"
            disabled={pending}
            onClick={() => {
              setDetail(null)
              cancelDraft()
            }}
          >
            Close note
          </Button>
        </div>
        {renderNoteActions()}
        {detail.history_available ? (
          <History
            key={detail.id}
            note={detail}
            route={route}
            current={current}
          />
        ) : null}
      </article>
    )
  }

  function selectCollection(id: string) {
    if (pending || editor) return
    setSelected(id)
    clearNotes()
    void run('list', { collection_id: id, offset: 0, limit: 10 })
  }

  function renderCollectionManagement() {
    if (!catalog) return null
    return (
      <>
        {Object.values(catalog.capabilities).some(Boolean) ? (
          <p>Manual changes affect BrainBro notes, not Hermes native memory.</p>
        ) : (
          <p>
            This agent is read only. Enable read-write and check its token to
            manage notes.
          </p>
        )}
        {can('create_collection') && !editor ? (
          <details className="bb-notebook-disclosure">
            <summary>New subcollection</summary>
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
          </details>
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
        <Attachments body={editor.body} imports={imports} />
        {can('import_file') ? (
          <details className="bb-notebook-disclosure">
            <summary>Attach a file from a URL</summary>
            <label htmlFor={fileUrlId}>File URL</label>
            <div className="bb-notebook-controls">
              <Input
                id={fileUrlId}
                type="url"
                autoComplete="off"
                maxLength={2048}
                placeholder="https://example.com/report.pdf"
                value={editor.fileUrl}
                disabled={pending}
                onChange={(event) =>
                  setEditor({ ...editor, fileUrl: event.target.value })
                }
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    event.preventDefault()
                    importFile()
                  }
                }}
              />
              <Button
                type="button"
                variant="outline"
                disabled={pending || !hasFileUrl}
                onClick={importFile}
              >
                Import file
              </Button>
            </div>
            <p className="bb-notebook-hint">
              Use a public link without secrets. BrainBro downloads a copy when
              you import. Save the note within 7 days to keep the file.
            </p>
          </details>
        ) : null}
        {hasFileUrl ? (
          <p className="bb-notebook-hint">
            Import or clear the file URL before saving.
          </p>
        ) : null}
        <div className="bb-notebook-actions">
          <Button
            type="submit"
            disabled={pending || !editor.title.trim() || hasFileUrl}
          >
            Save note
          </Button>
          <Button
            type="button"
            variant="ghost"
            disabled={pending}
            onClick={cancelDraft}
          >
            Cancel
          </Button>
        </div>
      </form>
    )
  }

  function renderPage() {
    return (
      <section className="bb-notebook-state">
        <div className="bb-notebook-section-heading">
          <h2>Notes</h2>
          {page?.items.length ? (
            <span className="bb-notebook-count">
              {offset + 1}–{offset + page.items.length} on this page
            </span>
          ) : null}
        </div>
        {page ? (
          <>
            <ul className="bb-notebook-notes">
              {page.items.map((note) => (
                <li
                  key={note.id}
                  className="bb-notebook-note"
                  data-selected={detail?.id === note.id}
                >
                  <h3>{note.title || 'Untitled note'}</h3>
                  <p className="bb-notebook-excerpt">{note.body}</p>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    disabled={pending || !!editor}
                    aria-current={detail?.id === note.id ? 'true' : undefined}
                    aria-controls={
                      detail?.id === note.id ? inspectorId : undefined
                    }
                    onClick={() => void run('detail', { id: note.id })}
                  >
                    Read full note
                  </Button>
                </li>
              ))}
            </ul>
            {!page.items.length ? <p>No visible notes on this page.</p> : null}
            <div className="bb-notebook-actions">
              <Button
                type="button"
                variant="outline"
                disabled={pending || !!editor || offset === 0}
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
                disabled={pending || !!editor || page.next_offset === null}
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
        ) : (
          <p>
            Choose Browse collection to see notes from the current collection.
          </p>
        )}
      </section>
    )
  }

  return (
    <>
      <section className="bb-notebook-state" aria-label="Collection controls">
        <div className="bb-notebook-section-heading">
          <h2>Collection workspace</h2>
          {can('create_note') ? (
            <Button
              type="button"
              disabled={pending || !selected || !!editor}
              onClick={newNote}
            >
              <Codicon name="add" size={16} />
              New note
            </Button>
          ) : null}
        </div>
        {catalog ? (
          <CollectionTree
            collections={catalog.collections}
            selected={selected}
            defaultId={catalog.default_collection_id}
            disabled={pending || !!editor}
            select={selectCollection}
          />
        ) : (
          <p>
            Load collections to choose one, or browse the agent’s default
            collection.
          </p>
        )}
        <div className="bb-notebook-collection-toolbar">
          <div className="bb-notebook-actions">
            <Button
              type="button"
              variant={catalog ? 'outline' : undefined}
              disabled={pending || !!editor}
              onClick={() => void run('collections', {})}
            >
              {catalog ? 'Reload collections' : 'Load collections'}
            </Button>
            <Button
              type="button"
              variant={catalog ? undefined : 'outline'}
              disabled={pending || !!editor}
              onClick={() =>
                void run('list', paramsFor({ offset: 0, limit: 10 }))
              }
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
        </div>
        {renderCollectionManagement()}
        {count !== null ? (
          <p>Organized items on server: {count} (before local suppression)</p>
        ) : null}
        {pending ? <p role="status">Loading collection…</p> : null}
        {error ? <p role="alert">{error}</p> : null}
        {notice ? <p role="status">{notice}</p> : null}
      </section>
      <div
        className="bb-notebook-collection-layout"
        data-split={!!(detail || editor)}
      >
        {renderPage()}
        {detail || editor ? (
          <section
            id={inspectorId}
            className="bb-notebook-inspector"
            tabIndex={-1}
            ref={inspector}
            aria-label="Note workspace"
          >
            {renderEditor()}
            {renderDetail()}
          </section>
        ) : null}
      </div>
    </>
  )
}
