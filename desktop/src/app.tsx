import {
  Button,
  Codicon,
  gatewayActivationEpoch,
  host,
  Input,
  type PluginContext,
  type ProfileRoute,
  ScrollArea,
} from '@hermes/plugin-sdk'
import {
  type FormEvent,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'

type Note = { id: string; title: string; body: string }
type SearchResult =
  | { success: true; items: Note[] }
  | { success: false; error: string }
type Roster = { routes: ProfileRoute[] } | { error: string }

function routeKey(route: ProfileRoute) {
  return JSON.stringify([
    route.connectionId,
    route.profile,
    route.targetProfile,
    route.mode,
  ])
}

export function App({ ctx }: { ctx: PluginContext }) {
  const [epoch, setEpoch] = useState(gatewayActivationEpoch)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    // The SDK counter is local state. No BrainBro polling or automatic searches.
    return ctx.setInterval(() => setEpoch(gatewayActivationEpoch()), 250)
  }, [ctx])

  return (
    <ScrollArea className="h-full min-h-0 w-full">
      <main className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-5 py-8">
        <header className="border-b border-border pb-5">
          <div className="mb-2 flex items-center gap-2 text-xs font-semibold uppercase tracking-widest text-muted-foreground">
            <Codicon name="notebook" size={16} />
            BrainBro · Read only
          </div>
          <h1 className="text-3xl font-semibold tracking-tight">
            Memory search
          </h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Find saved notes in the BrainBro collection connected to a Hermes
            agent.
          </p>
        </header>
        <AgentSearch
          key={`${epoch}:${attempt}`}
          epoch={epoch}
          reload={() => setAttempt((value) => value + 1)}
        />
      </main>
    </ScrollArea>
  )
}

function AgentSearch({ epoch, reload }: { epoch: number; reload: () => void }) {
  const [roster, setRoster] = useState<Roster | null>(null)
  const [selected, setSelected] = useState('')
  const routes = roster && 'routes' in roster ? roster.routes : []
  const route = routes.find((item) => routeKey(item) === selected)

  useEffect(() => {
    let current = true
    host.profileRoutes().then(
      (items) => {
        if (current && gatewayActivationEpoch() === epoch) {
          setRoster({
            routes: [
              ...new Map(items.map((item) => [routeKey(item), item])).values(),
            ],
          })
        }
      },
      () => {
        if (current && gatewayActivationEpoch() === epoch) {
          setRoster({
            error:
              'Could not load Hermes agents. Check the connection and try again.',
          })
        }
      },
    )
    return () => {
      current = false
    }
  }, [epoch])

  return (
    <>
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex min-w-0 flex-1 flex-col gap-1.5 text-sm font-medium">
          Hermes agent
          <select
            className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            disabled={routes.length === 0}
            value={selected}
            onChange={(event) => setSelected(event.target.value)}
          >
            <option value="">Select an agent</option>
            {routes.map((item) => (
              <option key={routeKey(item)} value={routeKey(item)}>
                {item.profile} ·{' '}
                {item.mode === 'local' ? 'Local' : item.connectionId}
              </option>
            ))}
          </select>
        </label>
        <Button
          type="button"
          variant="outline"
          disabled={!roster}
          onClick={reload}
        >
          Reload agents
        </Button>
      </div>
      {!roster ? <p role="status">Loading Hermes agents…</p> : null}
      {roster && 'error' in roster ? <p role="alert">{roster.error}</p> : null}
      {roster && 'routes' in roster && !routes.length ? (
        <p role="status">Connect a Hermes agent, then reload the list.</p>
      ) : null}
      {route ? <Search key={selected} route={route} epoch={epoch} /> : null}
    </>
  )
}

function Search({ route, epoch }: { route: ProfileRoute; epoch: number }) {
  const queryId = useId()
  const [query, setQuery] = useState('')
  const [pending, setPending] = useState(false)
  const [result, setResult] = useState<SearchResult | null>(null)
  const active = useRef(false)

  useLayoutEffect(() => {
    active.current = true
    return () => {
      active.current = false
    }
  }, [])

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = query.trim()
    const current = () => active.current && epoch === gatewayActivationEpoch()
    if (!text || text.length > 500 || pending || !current()) return

    setPending(true)
    setResult(null)
    try {
      const routes = await host.profileRoutes()
      if (!current()) return
      const registered = routes.find(
        (item) => routeKey(item) === routeKey(route),
      )
      if (!registered) {
        setResult({
          success: false,
          error: 'This agent route changed. Reload agents and try again.',
        })
        return
      }
      const response = await host.requestProfile<SearchResult>(
        registered,
        'plugin.brainbro.desktop.search',
        { profile: registered.targetProfile, query: text },
        90000,
        { spawnPriority: 'foreground' },
      )
      if (current()) setResult(response)
    } catch {
      if (current()) {
        setResult({
          success: false,
          error:
            'Could not reach BrainBro. Check that the plugin is enabled on this agent.',
        })
      }
    } finally {
      setPending(false)
    }
  }

  return (
    <>
      <form className="flex flex-wrap items-end gap-2" onSubmit={search}>
        <label
          htmlFor={queryId}
          className="flex min-w-0 flex-1 flex-col gap-1.5 text-sm font-medium"
        >
          Search notes
          <Input
            id={queryId}
            type="search"
            maxLength={500}
            required
            placeholder="A topic or a detail you remember"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </label>
        <Button
          type="submit"
          disabled={pending || !query.trim()}
          loading={pending}
        >
          Search
        </Button>
      </form>
      {pending ? <p role="status">Searching the collection…</p> : null}
      {result?.success === false ? <p role="alert">{result.error}</p> : null}
      {result?.success ? (
        <section
          aria-label="Search results"
          className="border-t border-border pt-4"
        >
          <p
            role="status"
            className="mb-3 text-xs font-semibold uppercase tracking-widest"
          >
            {result.items.length
              ? `Matches · ${result.items.length}`
              : 'No matching notes'}
          </p>
          <ul className="divide-y divide-border">
            {result.items.map((note) => (
              <li key={note.id} className="break-words py-4">
                <h2 className="font-semibold">
                  {note.title || 'Untitled note'}
                </h2>
                <p className="mt-1 whitespace-pre-wrap text-sm text-muted-foreground">
                  {note.body}
                </p>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </>
  )
}
