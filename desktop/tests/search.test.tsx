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
beforeEach(() => {
  vi.resetAllMocks()
  gatewayActivationEpoch.mockReturnValue(0)
  host.profileRoutes.mockResolvedValue([first, second])
  host.agents.mockResolvedValue({
    sources: [{ connectionId: 'work', label: 'Work server' }],
    agents: [],
  })
})
afterEach(cleanup)

async function choose(group: string) {
  const machine = await screen.findByRole('group', { name: group })
  const option = machine.querySelector('option')
  fireEvent.change(screen.getByLabelText('Hermes agent'), {
    target: { value: option?.value },
  })
}

function search() {
  fireEvent.change(screen.getByRole('searchbox'), {
    target: { value: 'A saved detail' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Search' }))
}

test('uses the registered route and clears private results on agent change', async () => {
  host.requestProfile.mockResolvedValue({
    success: true,
    items: [{ id: 'note', title: 'Saved fact', body: 'Private excerpt' }],
  })
  render(<App />)
  expect((screen.getByRole('searchbox') as HTMLInputElement).disabled).toBe(
    true,
  )
  await choose('Work server · Remote')
  expect(screen.getByText('desk · Work server · Remote')).toBeTruthy()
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
  await choose('This device')
  expect(screen.queryByText('Private excerpt')).toBeNull()
})

test('discards a response that arrives after a gateway activation change', async () => {
  let finish: (value: unknown) => void = () => {}
  host.requestProfile.mockReturnValue(
    new Promise((resolve) => {
      finish = resolve
    }),
  )
  render(<App />)
  await choose('This device')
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

test('changing agents while a search is pending discards its results', async () => {
  let finish: (value: unknown) => void = () => {}
  host.requestProfile
    .mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    .mockResolvedValueOnce({ success: true, items: [] })
  render(<App />)
  await choose('This device')
  search()
  await waitFor(() => expect(host.requestProfile).toHaveBeenCalledOnce())
  await choose('Work server · Remote')
  search()
  expect(await screen.findByText('No matching notes')).toBeTruthy()
  await act(async () => {
    finish({
      success: true,
      items: [{ id: 'old-agent', title: 'Stale note', body: 'Stale body' }],
    })
  })
  expect(screen.queryByText('Stale note')).toBeNull()
  expect(screen.getByText('No matching notes')).toBeTruthy()
})

test('expands the returned excerpt without making another request', async () => {
  const excerpt = 'First line\nSecond line\nThird line\nMore from the note'
  host.requestProfile.mockResolvedValue({
    success: true,
    items: [{ id: 'note', title: 'Backups', body: excerpt }],
  })
  render(<App />)
  await choose('This device')
  search()
  const expand = await screen.findByRole('button', {
    name: 'Show more: Backups',
  })
  expect(expand.getAttribute('aria-expanded')).toBe('false')
  expect(screen.queryByText(/More from the note/)).toBeNull()
  fireEvent.click(expand)
  expect(screen.getByText(/More from the note/)).toBeTruthy()
  expect(expand.getAttribute('aria-expanded')).toBe('true')
  expect(host.requestProfile).toHaveBeenCalledOnce()
})

test('shows setup guidance for older agent backends and never renders gateway error details', async () => {
  host.requestProfile
    .mockResolvedValueOnce({
      success: false,
      error: "Configure BrainBro in this profile's .env.",
    })
    .mockRejectedValueOnce(
      new Error('Method not found: private gateway detail'),
    )
  render(<App />)
  await choose('This device')
  search()
  expect(await screen.findByText(/open Memory → BrainBro/)).toBeTruthy()
  search()
  expect(
    await screen.findByText('BrainBro search is unavailable on this agent'),
  ).toBeTruthy()
  expect(screen.queryByText(/private gateway detail/)).toBeNull()
})
