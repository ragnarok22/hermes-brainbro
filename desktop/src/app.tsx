import {
  Button,
  Codicon,
  gatewayActivationEpoch,
  host,
  Input,
  type ProfileRoute,
  ScrollArea,
  useGatewayActivationEpoch,
} from '@hermes/plugin-sdk'
import {
  type Dispatch,
  type FormEvent,
  type SetStateAction,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react'
import { type AgentRoster, agentGroups, routeKey } from './agents'
import { CollectionBrowser, type OpenNote } from './browser'
import { Diagnostics } from './diagnostics'
import { useLayoutEffect } from './react-hooks'
import { type Note, type SearchState, searchAgent } from './search'
import { notebookStyles } from './styles'

const sections = {
  search: {
    label: 'Search',
    icon: 'search',
    title: 'Search notes',
    description: 'Find saved memories across your authorized collections.',
  },
  collections: {
    label: 'Collections',
    icon: 'folder',
    title: 'Collections',
    description:
      'Browse your notebook and manage notes when writes are allowed.',
  },
  connection: {
    label: 'Connection & sync',
    icon: 'pulse',
    title: 'Connection and sync',
    description:
      'Check BrainBro access and inspect the selected agent’s sync queue.',
  },
}
const sectionOrder = ['search', 'collections', 'connection'] as const
type Section = (typeof sectionOrder)[number]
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
  const [section, setSection] = useState<Section>('search')
  const [collapsed, setCollapsed] = useState(false)

  return (
    <div className="bb-notebook">
      <style>{notebookStyles}</style>
      <Notebook
        key={`${epoch}:${attempt}`}
        epoch={epoch}
        section={view === 'connection' ? 'connection' : section}
        navigate={view === 'connection' ? undefined : setSection}
        collapsed={collapsed}
        toggleNavigation={() => setCollapsed((value) => !value)}
        openNote={openNote}
        selected={selected}
        setSelected={setSelected}
        reload={() => setAttempt((value) => value + 1)}
      />
    </div>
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
        ? 'Choose a Hermes agent to access its BrainBro notebook.'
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
  section,
  navigate,
  collapsed,
  toggleNavigation,
  openNote,
  selected,
  setSelected,
}: {
  epoch: number
  reload: () => void
  section: Section
  navigate?: (section: Section) => void
  collapsed: boolean
  toggleNavigation: () => void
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
  const noAgent = (
    <section className="bb-notebook-state">
      <h2>{loading ? 'Loading agents' : 'No agent selected'}</h2>
      <p>{guidance}</p>
    </section>
  )

  return (
    <>
      <header className="bb-notebook-bar">
        <div className="bb-notebook-brand">
          <span className="bb-notebook-brand-icon" aria-hidden="true">
            <Codicon name="notebook" size={17} />
          </span>
          <div>
            <strong>BrainBro</strong>
            <span>Memory workspace</span>
          </div>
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
      <div className="bb-notebook-layout">
        {navigate ? (
          <SectionNavigation
            active={section}
            collapsed={collapsed}
            toggle={toggleNavigation}
            navigate={navigate}
          />
        ) : null}
        <div className="bb-notebook-workspace" key={agent?.key ?? 'no-agent'}>
          {(navigate ? sectionOrder : (['connection'] as const)).map((id) => (
            <div className="bb-notebook-pane" key={id} hidden={section !== id}>
              <ScrollArea className="h-full min-h-0 w-full">
                <main className="bb-notebook-page">
                  <div className="bb-notebook-heading">
                    <h1>{sections[id].title}</h1>
                    <p>{sections[id].description}</p>
                  </div>
                  {rosterFailed ? (
                    <p className="bb-notebook-roster-error" role="alert">
                      Could not load Hermes agents. Check your connection and
                      reload the list.
                    </p>
                  ) : null}
                  {id === 'search' ? (
                    <Search
                      route={agent?.route}
                      epoch={epoch}
                      label={agent?.label}
                      guidance={guidance}
                      reload={reload}
                    />
                  ) : !agent ? (
                    noAgent
                  ) : id === 'collections' ? (
                    <CollectionBrowser
                      route={agent.route}
                      epoch={epoch}
                      openNote={openNote}
                      visible={section === id}
                    />
                  ) : (
                    <Diagnostics
                      route={agent.route}
                      epoch={epoch}
                      label={agent.label}
                      visible={section === id}
                    />
                  )}
                </main>
              </ScrollArea>
            </div>
          ))}
        </div>
      </div>
    </>
  )
}

function SectionNavigation({
  active,
  collapsed,
  toggle,
  navigate,
}: {
  active: Section
  collapsed: boolean
  toggle: () => void
  navigate: (section: Section) => void
}) {
  return (
    <nav
      aria-label="BrainBro sections"
      className="bb-notebook-nav"
      data-collapsed={collapsed}
    >
      <p className="bb-notebook-nav-caption">Workspace</p>
      <div className="bb-notebook-nav-items">
        {sectionOrder.map((id) => {
          const { label, icon } = sections[id]
          return (
            <Button
              key={id}
              type="button"
              variant="ghost"
              className="bb-notebook-nav-button"
              aria-current={active === id ? 'page' : undefined}
              aria-label={label}
              title={label}
              onClick={() => navigate(id)}
            >
              <span className="bb-notebook-nav-icon" aria-hidden="true">
                <Codicon name={icon} size={17} />
              </span>
              <span className="bb-notebook-nav-label">{label}</span>
            </Button>
          )
        })}
      </div>
      <Button
        type="button"
        variant="ghost"
        className="bb-notebook-nav-toggle"
        aria-label={collapsed ? 'Expand navigation' : 'Collapse navigation'}
        title={collapsed ? 'Expand navigation' : 'Collapse navigation'}
        onClick={toggle}
      >
        <Codicon
          name={collapsed ? 'chevron-right' : 'chevron-left'}
          size={16}
        />
        <span className="bb-notebook-nav-label">Collapse</span>
      </Button>
    </nav>
  )
}

function Search({
  route,
  epoch,
  label,
  guidance,
  reload,
}: {
  route: ProfileRoute | undefined
  epoch: number
  label: string | undefined
  guidance: string
  reload: () => void
}) {
  const queryId = useId()
  const hintId = useId()
  const [query, setQuery] = useState('')
  const [state, setState] = useState<SearchState>({ type: 'ready' })
  const active = useRef(false)
  const pending = state.type === 'pending'

  useLayoutEffect(() => {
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
    <>
      <div className="bb-notebook-state bb-notebook-search">
        <form
          className="bb-notebook-form"
          aria-label="Search saved notes"
          onSubmit={submit}
        >
          <label htmlFor={queryId}>Find a saved note</label>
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
              {pending ? 'Searching…' : 'Search'}
            </Button>
          </div>
          <p id={hintId} className="bb-notebook-hint">
            {label ? (
              <>
                Authorized collections for <strong>{label}</strong>
              </>
            ) : (
              guidance
            )}
          </p>
        </form>
      </div>
      <p className="bb-notebook-announcement" role="status">
        {searchAnnouncement(state)}
      </p>
      <SearchFeedback state={state} reload={reload} />
    </>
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
  if (state.type !== 'results') return null

  const count = state.items.length
  return (
    <section
      aria-label={count ? 'Search results' : 'No matching notes'}
      className={count ? undefined : 'bb-notebook-state'}
    >
      <div className="bb-notebook-section-heading">
        <h2>{count ? 'Search results' : 'No matching notes'}</h2>
        {count ? (
          <span className="bb-notebook-count">{searchAnnouncement(state)}</span>
        ) : null}
      </div>
      {count ? (
        <ul className="bb-notebook-notes">
          {state.items.map((note) => (
            <NoteResult key={note.id} note={note} />
          ))}
        </ul>
      ) : (
        <p>Try a shorter phrase or a different detail you remember.</p>
      )}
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
