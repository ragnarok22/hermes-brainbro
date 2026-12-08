// Narrow declaration of the public Hermes Desktop SDK used by this plugin.
declare module '@hermes/plugin-sdk' {
  import type { ComponentProps, ComponentType, ReactNode } from 'react'
  import type { AgentRoster } from './agents'

  export type ProfileRoute = {
    profile: string
    targetProfile: string
    connectionId: string
    mode: 'local' | 'remote'
  }

  export interface PluginContext {
    os?: { openExternal(url: string): Promise<boolean> }
    registerSettingsPage?(page: {
      id: string
      title: string
      icon?: string
      render: () => ReactNode
    }): () => void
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
  export function useGatewayActivationEpoch(): number
  export const host: {
    agents?(): Promise<AgentRoster>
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
    ComponentProps<'button'> & {
      variant?: 'outline' | 'ghost'
      size?: 'icon' | 'sm'
    }
  >
  export const Badge: ComponentType<
    ComponentProps<'span'> & { variant?: 'outline' }
  >
  export const ConfirmDialog: ComponentType<{
    open: boolean
    onClose: () => void
    onConfirm: () => Promise<void>
    title: string
    description: string
    confirmLabel: string
  }>
  export const Input: ComponentType<ComponentProps<'input'>>
  export const ScrollArea: ComponentType<ComponentProps<'div'>>
  export const Codicon: ComponentType<{
    name: string
    size?: string | number
    className?: string
  }>
}
