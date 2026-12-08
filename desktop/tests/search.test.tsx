import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { App } from '../src/app'
import { gatewayActivationEpoch, host } from './sdk-mock'

const first = {
  profile: 'desk',
  targetProfile: 'alpha',
  connectionId: 'local',
  mode: 'local',
}
const second = {
  profile: 'desk',
  targetProfile: 'beta',
  connectionId: 'work',
  mode: 'remote',
}
const ctx = { setInterval: () => () => {}, registerMany: () => () => {} }

beforeEach(() => {
  vi.resetAllMocks()
  gatewayActivationEpoch.mockReturnValue(0)
  host.profileRoutes.mockResolvedValue([first, second])
})
afterEach(cleanup)

async function choose(name: string) {
  const option = (await screen.findByRole('option', {
    name,
  })) as HTMLOptionElement
  fireEvent.change(screen.getByLabelText('Hermes agent'), {
    target: { value: option.value },
  })
}

function search() {
  fireEvent.change(screen.getByRole('searchbox'), {
    target: { value: 'A saved detail' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Search', exact: true }))
}

test('uses the registered route and clears private results on agent change', async () => {
  host.requestProfile.mockResolvedValue({
    success: true,
    items: [{ id: 'note', title: 'Saved fact', body: 'Private excerpt' }],
  })
  render(<App ctx={ctx} />)
  await choose('desk · work')
  expect(host.requestProfile).not.toHaveBeenCalled()
  search()
  expect(await screen.findByText('Private excerpt')).toBeTruthy()
  expect(host.requestProfile).toHaveBeenCalledWith(
    second,
    'plugin.brainbro.desktop.search',
    { profile: 'beta', query: 'A saved detail' },
    90000,
    { spawnPriority: 'foreground' },
  )
  await choose('desk · Local')
  expect(screen.queryByText('Private excerpt')).toBeNull()
})

test('discards a response that arrives after a gateway activation change', async () => {
  let finish: (value: unknown) => void = () => {}
  host.requestProfile.mockReturnValue(
    new Promise((resolve) => {
      finish = resolve
    }),
  )
  render(<App ctx={ctx} />)
  await choose('desk · Local')
  search()
  await waitFor(() => expect(host.requestProfile).toHaveBeenCalledOnce())
  gatewayActivationEpoch.mockReturnValue(1)
  await act(async () => {
    finish({
      success: true,
      items: [{ id: 'note', title: 'Stale', body: 'Stale body' }],
    })
  })
  expect(screen.queryByText('Stale body')).toBeNull()
})
