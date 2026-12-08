import type { ComponentProps } from 'react'
import { vi } from 'vitest'

export const host = { profileRoutes: vi.fn(), requestProfile: vi.fn() }
export const gatewayActivationEpoch = vi.fn(() => 0)
export const Button = ({
  variant,
  loading,
  ...props
}: ComponentProps<'button'> & { variant?: string; loading?: boolean }) => (
  <button {...props} />
)
export const Input = (props: ComponentProps<'input'>) => <input {...props} />
export const ScrollArea = (props: ComponentProps<'div'>) => <div {...props} />
export const Codicon = () => null
