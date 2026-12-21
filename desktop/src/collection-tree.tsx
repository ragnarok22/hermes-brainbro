import { Codicon } from '@hermes/plugin-sdk'
import { useMemo, useState } from 'react'

export type Collection = {
  id: string
  name: string
  kind: string
  parent: string | null
  item_count: number
}

function indexCollections(collections: Collection[]) {
  const byId = new Map(collections.map((item) => [item.id, item]))
  const children = new Map<string | null, Collection[]>()
  for (const item of collections) {
    const parent = item.parent && byId.has(item.parent) ? item.parent : null
    const siblings = children.get(parent) ?? []
    siblings.push(item)
    children.set(parent, siblings)
  }
  return { byId, children }
}

function ancestors(byId: Map<string, Collection>, id: string) {
  const path: Collection[] = []
  const seen = new Set<string>()
  let current = byId.get(id)
  while (current && !seen.has(current.id)) {
    seen.add(current.id)
    path.push(current)
    current = current.parent ? byId.get(current.parent) : undefined
  }
  return path.reverse()
}

export function CollectionTree({
  collections,
  selected,
  defaultId,
  disabled,
  select,
}: {
  collections: Collection[]
  selected: string
  defaultId: string
  disabled: boolean
  select: (id: string) => void
}) {
  const { byId, children } = useMemo(
    () => indexCollections(collections),
    [collections],
  )
  const path = ancestors(byId, selected)
  const [expanded, setExpanded] = useState(
    () => new Set(path.map((item) => item.id)),
  )
  function toggle(id: string) {
    setExpanded((previous) => {
      const next = new Set(previous)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function choose(id: string) {
    const destination = ancestors(byId, id).map((item) => item.id)
    setExpanded((previous) => new Set([...previous, ...destination]))
    select(id)
  }

  function branch(parent: string | null): React.ReactNode {
    return (
      <ul>
        {children.get(parent)?.map((item) => {
          const open = expanded.has(item.id)
          const folder = children.has(item.id)
          const selectedHere = selected === item.id
          return (
            <li key={item.id}>
              <div className="bb-tree-row" data-selected={selectedHere}>
                {folder ? (
                  <button
                    type="button"
                    aria-expanded={open}
                    aria-label={`${open ? 'Collapse' : 'Expand'} ${item.name}`}
                    onClick={() => toggle(item.id)}
                  >
                    <Codicon
                      name={open ? 'chevron-down' : 'chevron-right'}
                      size={14}
                    />
                  </button>
                ) : (
                  <span />
                )}
                <button
                  type="button"
                  disabled={disabled}
                  aria-current={selectedHere ? 'location' : undefined}
                  onClick={() => choose(item.id)}
                >
                  <Codicon
                    name={
                      item.kind === 'project'
                        ? 'project'
                        : item.kind === 'area'
                          ? 'layers'
                          : 'folder'
                    }
                    size={16}
                  />
                  <span>{item.name}</span>
                  {item.id === defaultId ? <small>Default</small> : null}
                  <span className="bb-tree-count">{item.item_count}</span>
                </button>
              </div>
              {folder && open ? branch(item.id) : null}
            </li>
          )
        })}
      </ul>
    )
  }

  return (
    <div className="bb-tree">
      <nav className="bb-tree-path" aria-label="Collection path">
        {path.map((item) =>
          item.id === selected ? (
            <strong key={item.id}>{item.name}</strong>
          ) : (
            <button
              type="button"
              key={item.id}
              disabled={disabled}
              onClick={() => choose(item.id)}
            >
              {item.name}
              <Codicon name="chevron-right" size={13} />
            </button>
          ),
        )}
      </nav>
      <nav className="bb-tree-branches" aria-label="Collection hierarchy">
        {branch(null)}
      </nav>
    </div>
  )
}
