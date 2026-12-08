// Narrow declaration of the public Hermes Desktop SDK used by this plugin.
declare module '@hermes/plugin-sdk' {
  import type { ComponentProps, ComponentType, ReactNode } from 'react'

  export type ProfileRoute = {
    profile: string
    targetProfile: string
    connectionId: string
    mode: 'local' | 'remote'
  }

  export interface PluginContext {
    setInterval(callback: () => void, ms: number): () => void
    registerMany(
      contributions: Array<{
        id: string
        area: string
        data: Record<string, unknown>
        render?: () => ReactNode
      }>,
    ): () => void
  }

  export const ROUTES_AREA: string
  export const SIDEBAR_NAV_AREA: string
  export function gatewayActivationEpoch(): number
  export const host: {
    profileRoutes(): Promise<ProfileRoute[]>
    requestProfile<T>(
      route: ProfileRoute,
      method: string,
      params: Record<string, unknown>,
      timeoutMs: number,
      options: { spawnPriority: 'foreground' },
    ): Promise<T>
  }
  export const Button: ComponentType<
    ComponentProps<'button'> & { variant?: 'outline'; loading?: boolean }
  >
  export const Input: ComponentType<ComponentProps<'input'>>
  export const ScrollArea: ComponentType<ComponentProps<'div'>>
  export const Codicon: ComponentType<{
    name: string
    size?: string | number
    className?: string
  }>
}
