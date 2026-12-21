import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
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
  fireEvent.click(
    within(screen.getByRole('form', { name: 'Search saved notes' })).getByRole(
      'button',
      { name: 'Search' },
    ),
  )
}

function navigate(name: string) {
  fireEvent.click(
    within(
      screen.getByRole('navigation', { name: 'BrainBro sections' }),
    ).getByRole('button', { name }),
  )
}

test('shows one workspace at a time and retains a search when returning to it', async () => {
  host.requestProfile.mockResolvedValue({
    success: true,
    items: [{ id: 'note', title: 'Saved fact', body: 'Private excerpt' }],
  })
  render(<App />)
  await choose('This device')
  expect(screen.getAllByRole('main')).toHaveLength(1)
  expect(screen.queryByRole('button', { name: 'Browse collection' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Test connection' })).toBeNull()
  search()
  await screen.findByRole('heading', { name: 'Saved fact' })

  navigate('Collections')
  expect(screen.queryByRole('searchbox')).toBeNull()
  expect(screen.getByRole('button', { name: 'Browse collection' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Test connection' })).toBeNull()
  navigate('Connection & sync')
  expect(screen.queryByRole('button', { name: 'Browse collection' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Test connection' })).toBeTruthy()
  navigate('Search')
  expect(screen.getByRole('heading', { name: 'Saved fact' })).toBeTruthy()
  expect(host.requestProfile).toHaveBeenCalledOnce()
})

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
  expect(
    screen.getAllByText('desk · Work server · Remote').length,
  ).toBeGreaterThan(0)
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

test('revalidates the selected agent and clears private notes when the gateway changes', async () => {
  host.requestProfile.mockResolvedValue({
    success: true,
    items: [{ id: 'note', title: 'Saved fact', body: 'Private excerpt' }],
  })
  const { rerender } = render(<App />)
  await choose('This device')
  search()
  expect(await screen.findByText('Private excerpt')).toBeTruthy()

  gatewayActivationEpoch.mockReturnValue(1)
  rerender(<App />)
  expect(screen.queryByText('Private excerpt')).toBeNull()
  navigate('Connection & sync')
  expect(
    await screen.findByRole('button', { name: 'Test connection' }),
  ).toBeTruthy()
  expect(host.requestProfile).toHaveBeenCalledOnce()
  navigate('Search')

  host.profileRoutes.mockResolvedValue([second])
  gatewayActivationEpoch.mockReturnValue(2)
  rerender(<App />)
  await screen.findByRole('group', { name: 'Work server · Remote' })
  expect((screen.getByRole('searchbox') as HTMLInputElement).disabled).toBe(
    true,
  )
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

test('connection settings report queue status and only retry on explicit confirmation', async () => {
  const diagnostics = {
    writes_enabled: true,
    pending: 1,
    last_sync_error: 'tool_refused',
  }
  host.requestProfile
    .mockResolvedValueOnce({
      success: true,
      sync: diagnostics,
    })
    .mockResolvedValueOnce({
      success: true,
      status: { ...diagnostics, connected: true, server_writable: true },
    })
    .mockResolvedValueOnce({
      success: true,
      applied: true,
      sync: { ...diagnostics, pending: 0, last_sync_error: null },
    })

  render(<App view="connection" />)
  expect(
    screen.queryByRole('navigation', { name: 'BrainBro sections' }),
  ).toBeNull()
  expect(screen.queryByRole('searchbox')).toBeNull()
  await choose('Work server · Remote')
  fireEvent.click(screen.getByRole('button', { name: 'Refresh queue' }))
  expect(
    await screen.findByText(
      /BrainBro refused the operation. Check permissions/,
    ),
  ).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Retry sync' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Test connection' }))
  await screen.findByText('Connected')
  fireEvent.click(screen.getByRole('button', { name: 'Retry sync' }))
  expect(host.requestProfile.mock.calls.map((call) => call[1])).toEqual([
    'plugin.brainbro.desktop.sync_status',
    'plugin.brainbro.desktop.status',
  ])
  fireEvent.click(screen.getByRole('button', { name: 'Retry one operation' }))
  expect(await screen.findByText('One pending operation synced.')).toBeTruthy()
  expect(host.requestProfile).toHaveBeenLastCalledWith(
    second,
    'plugin.brainbro.desktop.retry_sync',
    { profile: 'beta', confirm: true },
    90000,
    { spawnPriority: 'foreground' },
  )
})

test('browses pages and opens a scoped full note only on explicit request', async () => {
  const id = '00000000-0000-0000-0000-000000000001'
  const note = {
    id,
    title: 'Saved notebook',
    body: 'Excerpt',
    url: `https://brainbro.example/notes/${id}`,
  }
  host.requestProfile
    .mockResolvedValueOnce({ success: true, items: [note], next_offset: 10 })
    .mockResolvedValueOnce({
      success: true,
      ...note,
      body: 'Complete note body',
      truncated: false,
    })
    .mockResolvedValueOnce({ success: true, items: [], next_offset: null })
    .mockResolvedValueOnce({ success: true, remote_organized_items: 12 })
  const openNote = vi.fn().mockResolvedValue(true)
  render(<App openNote={openNote} />)
  await choose('This device')
  navigate('Collections')
  expect(host.requestProfile).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Browse collection' }))
  await screen.findByText('Excerpt')
  fireEvent.click(screen.getByRole('button', { name: 'Read full note' }))
  await screen.findByText('Complete note body')
  expect(openNote).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Open in BrainBro' }))
  await waitFor(() => expect(openNote).toHaveBeenCalledWith(note.url))
  fireEvent.click(screen.getByRole('button', { name: 'Next page' }))
  await screen.findByText('No visible notes on this page.')
  fireEvent.click(screen.getByRole('button', { name: 'Load statistics' }))
  await screen.findByText(/Organized items on server: 12/)
  expect(host.requestProfile.mock.calls.map((call) => call[1])).toEqual([
    'plugin.brainbro.desktop.list',
    'plugin.brainbro.desktop.detail',
    'plugin.brainbro.desktop.list',
    'plugin.brainbro.desktop.stats',
  ])
})

test('clears collection loading when a request fails after a gateway change', async () => {
  host.requestProfile.mockImplementationOnce(async () => {
    gatewayActivationEpoch.mockReturnValue(1)
    throw new Error('Gateway disconnected')
  })
  render(<App />)
  await choose('This device')
  navigate('Collections')

  const browse = screen.getByRole<HTMLButtonElement>('button', {
    name: 'Browse collection',
  })
  fireEvent.click(browse)
  expect(browse.disabled).toBe(true)
  await waitFor(() => expect(browse.disabled).toBe(false))
  expect(screen.queryByText('Loading collection…')).toBeNull()
  expect(
    screen.queryByText('Collection browsing is unavailable on this agent.'),
  ).toBeNull()
})

test('shows blocked recall and only queue metadata', async () => {
  host.requestProfile
    .mockResolvedValueOnce({
      success: true,
      sync: {
        writes_enabled: true,
        pending: 1,
        recall_blocked: true,
        last_sync_error: null,
      },
    })
    .mockResolvedValueOnce({
      success: true,
      items: [
        {
          sequence: 1,
          operation_id: 'one',
          action: 'remove',
          target: 'user',
          last_error: 'tool_refused',
          blocked_reason: 'user_profile',
          age_seconds: 7200,
          attempt_count: 2,
          last_attempt_seconds_ago: 80,
          payload: 'private note',
        },
      ],
      next_offset: null,
    })
  render(<App view="connection" />)
  await choose('This device')
  fireEvent.click(screen.getByRole('button', { name: 'Refresh queue' }))
  await screen.findByText(/Blocked — administrator reconciliation required/)
  fireEvent.click(
    screen.getByRole('button', { name: 'Inspect pending operations' }),
  )
  await screen.findByText('#1 · remove · user')
  expect(screen.getByText('one')).toBeTruthy()
  expect(
    screen.getByText(/Queued 2h 0m ago · Attempts: 2 · Last attempt 1m ago/),
  ).toBeTruthy()
  expect(screen.getByText(/USER.md stays local/)).toBeTruthy()
  expect(screen.queryByText(/private note/)).toBeNull()
  expect(host.requestProfile.mock.calls.map((call) => call[1])).toEqual([
    'plugin.brainbro.desktop.sync_status',
    'plugin.brainbro.desktop.queue_page',
  ])
})

test('directs OAuth setup to the agent host and reports the active method after login', async () => {
  host.requestProfile
    .mockResolvedValueOnce({ success: false, code: 'oauth_required' })
    .mockResolvedValueOnce({
      success: true,
      status: { connected: true, auth: 'oauth', writes_enabled: false },
    })
  render(<App view="connection" />)
  await choose('This device')
  const check = screen.getByRole('button', { name: 'Test connection' })
  fireEvent.click(check)
  await screen.findByText(/Sign in to BrainBro on the agent host/)
  fireEvent.click(check)
  await screen.findByText('OAuth')
  expect(screen.queryByText(/Sign in to BrainBro/)).toBeNull()
})

test('hides retry when a capture has expired even on a writable server', async () => {
  host.requestProfile.mockResolvedValueOnce({
    success: true,
    status: {
      connected: true,
      server_writable: true,
      writes_enabled: true,
      pending: 2,
      last_sync_error: 'timeout',
      pending_head: {
        sequence: 7,
        action: 'add',
        target: 'memory',
        blocked_reason: 'capture_expired',
      },
      sync_guidance: 'private backend text',
    },
  })
  render(<App view="connection" />)
  await choose('This device')
  fireEvent.click(screen.getByRole('button', { name: 'Test connection' }))
  await screen.findByText(/23-hour retry window ended/)
  expect(screen.getByText('#7 · add · memory')).toBeTruthy()
  expect(screen.queryByText(/private backend text/)).toBeNull()
  expect(screen.queryByRole('button', { name: 'Retry sync' })).toBeNull()
})

test('keeps unrelated branches collapsed across navigation between collection roots', async () => {
  const row = (id: string, parent: string | null) => ({
    id,
    parent,
    name: id,
    kind: 'resource',
    item_count: 0,
  })
  host.requestProfile
    .mockResolvedValueOnce({
      success: true,
      collections: [
        row('Home', null),
        row('Travel', 'Home'),
        row('Spain', 'Travel'),
        row('Work', null),
      ],
      default_collection_id: 'Spain',
      capabilities: {},
    })
    .mockResolvedValue({ success: true, items: [], next_offset: null })
  render(<App />)
  await choose('This device')
  navigate('Collections')
  fireEvent.click(screen.getByRole('button', { name: 'Load collections' }))
  const tree = within(await screen.findByLabelText('Collection hierarchy'))
  expect(tree.getByText('Spain')).toBeTruthy()
  fireEvent.click(tree.getByRole('button', { name: 'Collapse Home' }))
  fireEvent.click(tree.getByRole('button', { name: 'Work 0' }))
  await screen.findByText('No visible notes on this page.')
  expect(tree.queryByText('Travel')).toBeNull()
  expect(
    within(screen.getByLabelText('Collection path')).getByText('Work'),
  ).toBeTruthy()
})

test('discovers authorized collections and creates a note in the selected destination', async () => {
  const catalog = {
    success: true,
    collections: [
      {
        id: 'one',
        name: 'Memory',
        kind: 'resource',
        parent: null,
        item_count: 0,
      },
      {
        id: 'two',
        name: 'Projects',
        kind: 'project',
        parent: 'one',
        item_count: 3,
      },
    ],
    default_collection_id: 'one',
    capabilities: {
      create_note: true,
      create_collection: true,
      edit_note: true,
      organize_note: true,
      archive_note: true,
    },
  }
  host.requestProfile
    .mockResolvedValueOnce(catalog)
    .mockResolvedValueOnce({ success: true, items: [], next_offset: null })
    .mockResolvedValueOnce({ success: true, id: 'note' })
    .mockResolvedValueOnce(catalog)
  render(<App />)
  await choose('This device')
  navigate('Collections')
  fireEvent.click(screen.getByRole('button', { name: 'Load collections' }))
  const tree = within(await screen.findByLabelText('Collection hierarchy'))
  expect(
    tree
      .getByRole('button', { name: 'Memory Default 0' })
      .getAttribute('aria-current'),
  ).toBe('location')
  fireEvent.click(tree.getByRole('button', { name: 'Collapse Memory' }))
  expect(tree.queryByText('Projects')).toBeNull()
  fireEvent.click(tree.getByRole('button', { name: 'Expand Memory' }))
  fireEvent.click(tree.getByRole('button', { name: 'Projects 3' }))
  await screen.findByText('No visible notes on this page.')
  expect(
    within(screen.getByLabelText('Collection path')).getByText('Projects'),
  ).toBeTruthy()
  expect(host.requestProfile.mock.calls[1][2].collection_id).toBe('two')
  fireEvent.click(screen.getByRole('button', { name: 'New note' }))
  expect(screen.queryByText('Attach a file from a URL')).toBeNull()
  fireEvent.change(screen.getByLabelText('Note title'), {
    target: { value: 'Manual note' },
  })
  fireEvent.change(screen.getByLabelText('Note body (Markdown)'), {
    target: { value: '**Hello**' },
  })
  navigate('Search')
  expect(screen.queryByRole('textbox', { name: 'Note title' })).toBeNull()
  navigate('Collections')
  expect(screen.getByLabelText<HTMLInputElement>('Note title').value).toBe(
    'Manual note',
  )
  fireEvent.click(screen.getByRole('button', { name: 'Save note' }))
  await screen.findByText('Changes saved.')
  expect(host.requestProfile).toHaveBeenCalledWith(
    first,
    'plugin.brainbro.desktop.manage',
    {
      profile: 'alpha',
      action: 'create_note',
      title: 'Manual note',
      body: '**Hello**',
      collection_id: 'two',
      operation_id: expect.any(String),
    },
    90000,
    { spawnPriority: 'foreground' },
  )
})

test('imports into a draft only on request and saves just the attachment Markdown', async () => {
  const catalog = {
    success: true,
    collections: [
      {
        id: 'one',
        name: 'Memory',
        kind: 'resource',
        parent: null,
        item_count: 0,
      },
    ],
    default_collection_id: 'one',
    capabilities: { create_note: true, import_file: true },
  }
  const url = 'https://files.example/notes.pdf'
  const id = '00000000-0000-0000-0000-000000000003'
  const markdown = `![notes.pdf](attachments/${id}.pdf)`
  host.requestProfile
    .mockResolvedValueOnce(catalog)
    .mockResolvedValueOnce({
      success: false,
      code: 'tool_refused',
      error: 'private details',
    })
    .mockResolvedValueOnce({
      success: true,
      id,
      markdown,
      filename: 'notes.pdf',
      kind: 'file',
      size: 1536,
    })
    .mockResolvedValueOnce({ success: true, id: 'note' })
    .mockResolvedValueOnce(catalog)
  render(<App />)
  await choose('Work server · Remote')
  navigate('Collections')
  fireEvent.click(screen.getByRole('button', { name: 'Load collections' }))
  fireEvent.click(await screen.findByRole('button', { name: 'New note' }))
  fireEvent.change(screen.getByLabelText('Note title'), {
    target: { value: 'Report' },
  })
  const body = screen.getByLabelText<HTMLTextAreaElement>(
    'Note body (Markdown)',
  )
  fireEvent.change(body, { target: { value: 'Draft' } })
  fireEvent.click(screen.getByText('Attach a file from a URL'))
  const input = screen.getByLabelText<HTMLInputElement>('File URL')
  for (const query of [
    'X-Amz-Signature=secret',
    '%2574oken=secret',
    'key-pair-id=secret',
  ]) {
    fireEvent.change(input, { target: { value: `${url}?${query}` } })
    fireEvent.click(screen.getByRole('button', { name: 'Import file' }))
    expect(
      screen.getByText(/without credentials, signed parameters/),
    ).toBeTruthy()
    expect(host.requestProfile).toHaveBeenCalledOnce()
  }
  fireEvent.change(input, { target: { value: url } })
  expect(host.requestProfile).toHaveBeenCalledOnce()
  fireEvent.keyDown(input, { key: 'Enter' })
  await screen.findByText(/could not import the file/)
  expect(screen.queryByText('private details')).toBeNull()
  expect(body.value).toBe('Draft')
  expect(input.value).toBe(url)
  fireEvent.click(screen.getByRole('button', { name: 'Import file' }))
  await screen.findByText(/File imported into the draft/)
  expect(host.requestProfile).toHaveBeenCalledTimes(3)
  expect(host.requestProfile).toHaveBeenLastCalledWith(
    second,
    'plugin.brainbro.desktop.manage',
    { profile: 'beta', action: 'import_file', url },
    150000,
    { spawnPriority: 'foreground' },
  )
  expect(input.value).toBe('')
  expect(body.value).toBe(`Draft\n\n${markdown}`)
  expect(screen.getByText('File · PDF · 1.5 KiB')).toBeTruthy()
  fireEvent.change(body, { target: { value: 'Draft' } })
  expect(screen.queryByLabelText('Attachments')).toBeNull()
  fireEvent.change(body, { target: { value: `Draft\n\n${markdown}` } })
  fireEvent.click(screen.getByRole('button', { name: 'Save note' }))
  await screen.findByText('Changes saved.')
  expect(host.requestProfile.mock.calls[3]?.[2]).toEqual({
    profile: 'beta',
    action: 'create_note',
    title: 'Report',
    body: `Draft\n\n${markdown}`,
    collection_id: 'one',
    operation_id: expect.any(String),
  })
})

test('attachment cards recognize local file links and open only the verified parent note', async () => {
  const id = '00000000-0000-0000-0000-000000000001'
  const file = '00000000-0000-0000-0000-000000000002'
  const video = `![demo \\[1\\].mp4](attachments/${file}.mp4)`
  const body = [
    video,
    video,
    `![](attachments/${id}.png)`,
    `![external](https://other.example/attachments/${id}.png)`,
    `![invalid](attachments/${id}.pdf?secret=value)`,
    `![path](attachments/../${id}.jpg)`,
    '![bad](attachments/not-a-uuid.mp3)',
  ].join('\n')
  const url = `https://brainbro.example/notes/${id}`
  const note = { id, title: 'Media', url, body: 'Excerpt' }
  host.requestProfile
    .mockResolvedValueOnce({ success: true, items: [note], next_offset: null })
    .mockResolvedValueOnce({ success: true, ...note, body, truncated: false })
  const openNote = vi.fn().mockResolvedValue(true)
  render(<App openNote={openNote} />)
  await choose('This device')
  navigate('Collections')
  fireEvent.click(screen.getByRole('button', { name: 'Browse collection' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Read full note' }))
  const cards = within(await screen.findByLabelText('Attachments'))
  expect(cards.getAllByRole('listitem')).toHaveLength(2)
  expect(cards.getByText('demo [1].mp4')).toBeTruthy()
  expect(cards.getByText('Video · MP4')).toBeTruthy()
  expect(cards.getByText('Image · PNG')).toBeTruthy()
  expect(document.querySelector('img,video,audio,iframe,a[href]')).toBeNull()
  expect(openNote).not.toHaveBeenCalled()
  fireEvent.click(
    cards.getByRole('button', { name: /Open note in BrainBro to view demo/ }),
  )
  expect(openNote).toHaveBeenCalledWith(url)
  expect(host.requestProfile).toHaveBeenCalledTimes(2)
  await choose('Work server · Remote')
  expect(screen.queryByLabelText('Attachments')).toBeNull()
})

test('loads revision pages on demand and compares the selected revision in the active profile', async () => {
  const note = {
    id: 'note',
    title: 'Today',
    body: 'New body',
    history_available: true,
    truncated: false,
  }
  const latest = {
    id: 'latest',
    title: 'Today',
    saved_at: '2026-12-21T09:00:00Z',
    by: 'user',
    via: 'web',
  }
  const earlier = {
    ...latest,
    id: 'earlier',
    title: 'First draft',
    by: 'Writer',
    via: 'mcp',
  }
  host.requestProfile
    .mockResolvedValueOnce({ success: true, items: [note], next_offset: null })
    .mockResolvedValueOnce({ success: true, ...note })
    .mockResolvedValueOnce({
      success: true,
      revisions: [latest],
      total: 6,
      next_offset: 5,
    })
    .mockResolvedValueOnce({
      success: true,
      revisions: [earlier],
      total: 6,
      next_offset: null,
    })
    .mockResolvedValueOnce({
      success: true,
      ...earlier,
      note_id: note.id,
      body: 'Old body',
      truncated: false,
    })
    .mockResolvedValueOnce({
      success: false,
      code: 'access_denied',
      error: 'private backend text',
    })
  render(<App />)
  await choose('This device')
  navigate('Collections')
  fireEvent.click(screen.getByRole('button', { name: 'Browse collection' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Read full note' }))
  const history = within(await screen.findByLabelText('Note history'))
  expect(host.requestProfile).toHaveBeenCalledTimes(2)
  fireEvent.click(history.getByText('View history'))
  fireEvent.click(await history.findByText('Older revisions'))
  fireEvent.click(await history.findByText(/Writer via mcp/))
  const comparison = within(await history.findByLabelText('Compare versions'))
  expect(comparison.getByText('Old body')).toBeTruthy()
  expect(comparison.getByText('New body')).toBeTruthy()
  expect(host.requestProfile.mock.calls[3]?.[2]).toEqual({
    id: 'note',
    profile: 'alpha',
    offset: 5,
    limit: 5,
  })
  expect(host.requestProfile.mock.calls[4]?.[2]).toEqual({
    id: 'note',
    profile: 'alpha',
    revision_id: 'earlier',
  })
  fireEvent.click(history.getByText('Newer revisions'))
  await history.findByRole('alert')
  expect(screen.queryByText('Old body')).toBeNull()
  expect(screen.queryByText('private backend text')).toBeNull()
})

test('loads a note for editing with its version and requires confirmation before archive', async () => {
  const id = '00000000-0000-0000-0000-000000000001'
  const catalog = {
    success: true,
    collections: [
      {
        id: 'one',
        name: 'Memory',
        kind: 'resource',
        parent: null,
        item_count: 1,
      },
    ],
    default_collection_id: 'one',
    capabilities: {
      create_note: false,
      create_collection: false,
      edit_note: true,
      organize_note: false,
      archive_note: true,
    },
  }
  const note = {
    id,
    title: 'Saved note',
    body: 'Body',
    url: `https://brainbro.example/notes/${id}`,
  }
  const detail = {
    success: true,
    ...note,
    truncated: false,
    version: 'v1',
    collections: ['one'],
    editable: true,
  }
  host.requestProfile
    .mockResolvedValueOnce(catalog)
    .mockResolvedValueOnce({ success: true, items: [note], next_offset: null })
    .mockResolvedValueOnce(detail)
    .mockResolvedValueOnce({ success: true, id })
    .mockResolvedValueOnce(catalog)
  render(<App />)
  await choose('This device')
  navigate('Collections')
  fireEvent.click(screen.getByRole('button', { name: 'Load collections' }))
  await screen.findByLabelText('Collection hierarchy')
  fireEvent.click(screen.getByRole('button', { name: 'Browse collection' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Read full note' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Edit note' }))
  expect((screen.getByLabelText('Note title') as HTMLInputElement).value).toBe(
    'Saved note',
  )
  expect(screen.queryByRole('button', { name: 'Archive note' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Close note' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  fireEvent.click(screen.getByRole('button', { name: 'Archive note' }))
  expect(host.requestProfile).toHaveBeenCalledTimes(3)
  fireEvent.click(screen.getByRole('button', { name: 'Archive' }))
  await screen.findByText('Note archived.')
  expect(host.requestProfile).toHaveBeenCalledWith(
    first,
    'plugin.brainbro.desktop.manage',
    {
      profile: 'alpha',
      action: 'archive_note',
      id,
      version: 'v1',
      confirm: true,
    },
    90000,
    { spawnPriority: 'foreground' },
  )
})
