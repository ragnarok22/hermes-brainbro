import { host, type ProfileRoute } from '@hermes/plugin-sdk'
import { routeKey } from './agents'

export class AgentRouteChanged extends Error {}

export async function requestAgent<T>(
  route: ProfileRoute,
  method: string,
  params: Record<string, unknown>,
  current: () => boolean,
): Promise<T | undefined> {
  const routes = await host.profileRoutes()
  if (!current()) return
  const key = routeKey(route)
  const registered = routes.find((item) => routeKey(item) === key)
  if (!registered) throw new AgentRouteChanged()
  return host.requestProfile<T>(
    registered,
    `plugin.brainbro.desktop.${method}`,
    { ...params, profile: registered.targetProfile },
    // Import may wait up to 60s for the download after the standard MCP checks.
    method === 'manage' && params.action === 'import_file' ? 150000 : 90000,
    { spawnPriority: 'foreground' },
  )
}
