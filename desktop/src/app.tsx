import {
  Badge,
  Button,
  Codicon,
  gatewayActivationEpoch,
  host,
  Input,
  type ProfileRoute,
  ScrollArea,
  useGatewayActivationEpoch,
} from '@hermes/plugin-sdk'
import React, {
  type FormEvent,
  type Dispatch,
  type SetStateAction,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react'
import { type AgentRoster, agentGroups, routeKey } from './agents'
import { CollectionBrowser, type OpenNote } from './browser'
import { Diagnostics } from './diagnostics'
import { type Note, type SearchState, searchAgent } from './search'
import { notebookStyles } from './styles'

type View = 'notes' | 'connection'

export function App({
  view = 'notes',
  openNote,
}: {
  view?: View
  openNote?: OpenNote
}) {
  const epoch = useGatewayActivationEpoch()
  const [attempt, setAttempt] = useState(0)
  const [selected, setSelected] = useState('')

  return (
    <>
      <style>{notebookStyles}</style>
      <ScrollArea className="h-full min-h-0 w-full">
        <Notebook
          key={`${epoch}:${attempt}`}
          epoch={epoch}
          view={view}
          openNote={openNote}
          selected={selected}
          setSelected={setSelected}
          reload={() => setAttempt((value) => value + 1)}
        />
      </ScrollArea>
    </>
  )
}

function useAgentRoutes(
  epoch: number,
  setSelected: Dispatch<SetStateAction<string>>,
) {
  const [routes, setRoutes] = useState<ProfileRoute[] | null>(null)
  const [rosterFailed, setRosterFailed] = useState(false)
  const [metadata, setMetadata] = useState<AgentRoster>()
  const groups = routes ? agentGroups(routes, metadata) : []
  const loading = !routes && !rosterFailed
  const guidance = loading
    ? 'Loading Hermes agents…'
    : rosterFailed
      ? 'Reload agents to try again.'
      : groups.length
        ? 'Choose a Hermes agent to start searching.'
        : 'Connect a Hermes agent, then reload the list.'

  useEffect(() => {
    let mounted = true
    const current = () => mounted && gatewayActivationEpoch() === epoch
    host.profileRoutes().then(
      (items) => {
        if (!current()) return
        setRoutes(items)
        // A gateway change invalidates notes, but the user's explicit choice
        // remains usable if the same route is still in the registry.
        setSelected((key) =>
          items.some((item) => routeKey(item) === key) ? key : '',
        )
      },
      () => {
        if (current()) setRosterFailed(true)
      },
    )
    // Names are optional. Only profileRoutes() supplies descriptors for RPC.
    host.agents?.().then(
      (roster) => {
        if (current()) setMetadata(roster)
      },
      () => {},
    )
    return () => {
      mounted = false
    }
  }, [epoch, setSelected])

  return { groups, loading, rosterFailed, guidance }
}

function Notebook({
  epoch,
  reload,
  view,
  openNote,
  selected,
  setSelected,
}: {
  epoch: number
  reload: () => void
  view: View
  openNote?: OpenNote
  selected: string
  setSelected: Dispatch<SetStateAction<string>>
}) {
  const { groups, loading, rosterFailed, guidance } = useAgentRoutes(
    epoch,
    setSelected,
  )
  const agent = groups
    .flatMap((group) => group.agents)
    .find((item) => item.key === selected)

  return (
    <div className="bb-notebook">
      <header className="bb-notebook-bar">
        <div className="bb-notebook-brand">
          <Codicon name="notebook" size={18} />
          <strong>BrainBro</strong>
          {view === 'notes' ? (
            <Badge variant="outline">Notes are read only</Badge>
          ) : null}
        </div>
        <div className="bb-notebook-agents">
          <label className="bb-notebook-picker">
            <span>Hermes agent</span>
            <select
              disabled={!groups.length}
              value={selected}
              onChange={(event) => setSelected(event.target.value)}
            >
              <option value="">
                {loading ? 'Loading agents…' : 'Choose an agent'}
              </option>
              {groups.map((group) => (
                <optgroup key={group.key} label={group.label}>
                  {group.agents.map((item) => (
                    <option key={item.key} value={item.key}>
                      {item.name}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
          </label>
          <Button
            type="button"
            variant="outline"
            size="icon"
            title="Reload agents"
            aria-label="Reload agents"
            disabled={loading}
            onClick={reload}
          >
            <Codicon name="refresh" size={16} />
          </Button>
        </div>
      </header>
      {rosterFailed ? (
        <p className="bb-notebook-roster-error" role="alert">
          Could not load Hermes agents. Check your connection and reload the
          list.
        </p>
      ) : null}
      {view === 'notes' ? (
        <Search
          key={`search:${agent?.key ?? 'no-agent'}`}
          route={agent?.route}
          epoch={epoch}
          label={agent?.label}
          guidance={guidance}
          reload={reload}
          openNote={openNote}
        />
      ) : null}
      {agent ? (
        <Diagnostics
          key={`diagnostics:${agent.key}`}
          route={agent.route}
          epoch={epoch}
          label={agent.label}
        />
      ) : view === 'connection' ? (
        <div className="bb-notebook-page">
          <section className="bb-notebook-state">
            <h2>Connection and sync</h2>
            <p>{guidance}</p>
          </section>
        </div>
      ) : null}
    </div>
  )
}

function Search({
  route,
  epoch,
  label,
  guidance,
  reload,
  openNote,
}: {
  route: ProfileRoute | undefined
  epoch: number
  label: string | undefined
  guidance: string
  reload: () => void
  openNote?: OpenNote
}) {
  const queryId = useId()
  const hintId = useId()
  const [query, setQuery] = useState('')
  const [state, setState] = useState<SearchState>({ type: 'ready' })
  const active = useRef(false)
  const pending = state.type === 'pending'

  React.useLayoutEffect(() => {
    active.current = true
    return () => {
      active.current = false
    }
  }, [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = query.trim()
    const current = () => active.current && epoch === gatewayActivationEpoch()
    if (!route || !text || text.length > 500 || pending || !current()) return

    setState({ type: 'pending' })
    const result = await searchAgent(route, text, current)
    if (result && current()) setState(result)
  }

  return (
    <main className="bb-notebook-page" aria-labelledby="brainbro-heading">
      <section className="bb-notebook-cover">
        <div className="bb-notebook-emblem" aria-hidden="true">
          <Codicon name="notebook" size={25} />
        </div>
        <h1 id="brainbro-heading">Find a saved note</h1>
        <p className="bb-notebook-intro">
          Search the BrainBro notes connected to your Hermes agent.
        </p>
        <form className="bb-notebook-form" onSubmit={submit}>
          <label htmlFor={queryId}>Search notes</label>
          <div className="bb-notebook-controls">
            <Input
              id={queryId}
              type="search"
              aria-describedby={hintId}
              placeholder="e.g. What did we decide about backups?"
              maxLength={500}
              required
              disabled={!route}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <Button
              type="submit"
              disabled={!route || !query.trim()}
              aria-disabled={pending || undefined}
            >
              <Codicon name="search" size={16} />
              Search
            </Button>
          </div>
          <p id={hintId} className="bb-notebook-hint">
            {label ? (
              <>
                Collection for <strong>{label}</strong>
              </>
            ) : (
              guidance
            )}
          </p>
        </form>
      </section>
      <p className="bb-notebook-announcement" role="status">
        {searchAnnouncement(state)}
      </p>
      <SearchFeedback state={state} reload={reload} />
      {route ? (
        <CollectionBrowser route={route} epoch={epoch} openNote={openNote} />
      ) : null}
    </main>
  )
}

function searchAnnouncement(state: SearchState) {
  if (state.type === 'pending') return 'Searching notes…'
  if (state.type !== 'results') return ''
  const count = state.items.length
  return count === 1 ? '1 note found' : `${count} notes found`
}

function SearchFeedback({
  state,
  reload,
}: {
  state: SearchState
  reload: () => void
}) {
  if (state.type === 'error') {
    return (
      <section className="bb-notebook-state">
        <div role="alert">
          <h2>{state.title}</h2>
          <p>{state.description}</p>
        </div>
        {state.reload ? (
          <Button type="button" variant="outline" onClick={reload}>
            Reload agents
          </Button>
        ) : null}
      </section>
    )
  }
  if (state.type === 'pending')
    return (
      <p className="bb-notebook-progress" aria-hidden="true">
        Searching notes…
      </p>
    )
  if (state.type !== 'results') return null

  const count = state.items.length
  return (
    <section aria-labelledby="brainbro-results">
      <h2 id="brainbro-results" className="bb-notebook-results-heading">
        {count ? 'Search results' : 'No matching notes'}
      </h2>
      <p className="bb-notebook-result-count">
        {count
          ? searchAnnouncement(state)
          : 'Try a shorter phrase or a different detail you remember.'}
      </p>
      {count ? (
        <ul className="bb-notebook-notes">
          {state.items.map((note) => (
            <NoteResult key={note.id} note={note} />
          ))}
        </ul>
      ) : null}
    </section>
  )
}

function NoteResult({ note }: { note: Note }) {
  const excerptId = useId()
  const [expanded, setExpanded] = useState(false)
  const title = note.title.trim() || 'Untitled note'
  const excerpt = note.body.trim()
  const firstLines = excerpt.split('\n').slice(0, 3).join('\n')
  const characters = Array.from(firstLines)
  const preview = characters.slice(0, 220).join('').trimEnd()
  const hasMore = preview !== excerpt

  return (
    <li className="bb-notebook-note">
      <h3>{title}</h3>
      <p id={excerptId} className="bb-notebook-excerpt">
        {(expanded ? excerpt : `${preview}${hasMore ? '…' : ''}`) ||
          'No excerpt available.'}
      </p>
      {hasMore ? (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          aria-expanded={expanded}
          aria-controls={excerptId}
          aria-label={`${expanded ? 'Show less' : 'Show more'}: ${title}`}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? 'Show less' : 'Show more'}
          <Codicon name={expanded ? 'chevron-up' : 'chevron-down'} size={14} />
        </Button>
      ) : null}
    </li>
  )
}
