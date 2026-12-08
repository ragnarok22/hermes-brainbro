import type { ComponentProps } from 'react'
import { vi } from 'vitest'

export const host = {
  agents: vi.fn(),
  profileRoutes: vi.fn(),
  requestProfile: vi.fn(),
}
export const gatewayActivationEpoch = vi.fn(() => 0)
export const useGatewayActivationEpoch = gatewayActivationEpoch
export const Button = ({
  variant,
  size,
  ...props
}: ComponentProps<'button'> & { variant?: string; size?: string }) => (
  <button {...props} />
)
export const Badge = ({
  variant,
  ...props
}: ComponentProps<'span'> & { variant?: string }) => <span {...props} />
export const Input = (props: ComponentProps<'input'>) => <input {...props} />
export const ScrollArea = (props: ComponentProps<'div'>) => <div {...props} />
export const Codicon = () => null

export function ConfirmDialog({
  title,
  onConfirm,
  confirmLabel,
  onClose,
}: {
  title: string
  onConfirm: () => Promise<void>
  confirmLabel: string
  onClose: () => void
}) {
  return (
    <div role="dialog" aria-label={title}>
      <button
        type="button"
        onClick={async () => {
          try {
            await onConfirm()
            onClose()
          } catch (error) {
            console.error('Confirmation failed:', error)
          }
        }}
      >
        {confirmLabel}
      </button>
    </div>
  )
}
