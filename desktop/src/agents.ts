import type { ProfileRoute } from '@hermes/plugin-sdk'

export type AgentRoster = {
  agents?: Array<{
    connectionId: string
    profile: string
    targetProfile?: string
    connectionLabel?: string
    profileMetadata?: { display_name?: string }
  }>
  sources?: Array<{ connectionId: string; label: string }>
}

type AgentGroup = {
  key: string
  label: string
  agents: Array<{
    key: string
    route: ProfileRoute
    name: string
    label: string
  }>
}

export function routeKey(route: ProfileRoute) {
  return JSON.stringify([
    route.connectionId,
    route.profile,
    route.targetProfile,
    route.mode,
  ])
}

export function agentGroups(routes: ProfileRoute[], metadata?: AgentRoster) {
  const groups = new Map<string, AgentGroup>()
  const unique = new Map(routes.map((route) => [routeKey(route), route]))
  const sources = new Map(
    metadata?.sources?.map((source) => [source.connectionId, source.label]),
  )
  const rows = new Map(
    metadata?.agents?.map((row) => [
      JSON.stringify([
        row.connectionId,
        row.profile,
        row.targetProfile || row.profile,
      ]),
      row,
    ]),
  )
  for (const [key, route] of unique) {
    const row = rows.get(
      JSON.stringify([route.connectionId, route.profile, route.targetProfile]),
    )
    const source = sources.get(route.connectionId)
    const machine =
      route.mode === 'local'
        ? 'This device'
        : source?.trim() || row?.connectionLabel?.trim() || route.connectionId
    const groupKey = JSON.stringify([route.mode, route.connectionId])
    const group = groups.get(groupKey) ?? {
      key: groupKey,
      label: route.mode === 'local' ? machine : `${machine} · Remote`,
      agents: [],
    }
    const name = row?.profileMetadata?.display_name?.trim() || route.profile
    group.agents.push({ key, route, name, label: `${name} · ${group.label}` })
    groups.set(groupKey, group)
  }

  for (const group of groups.values()) {
    const counts = new Map<string, number>()
    for (const { name } of group.agents) {
      counts.set(name, (counts.get(name) ?? 0) + 1)
    }
    for (const agent of group.agents) {
      if ((counts.get(agent.name) ?? 0) < 2) continue
      agent.name = `${agent.name} (${agent.route.targetProfile})`
      agent.label = `${agent.name} · ${group.label}`
    }
  }
  return [...groups.values()]
}
