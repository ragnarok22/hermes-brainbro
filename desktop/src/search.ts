import type { ProfileRoute } from '@hermes/plugin-sdk'
import { describeError } from './errors'
import { AgentRouteChanged, requestAgent } from './rpc'

export type Note = { id: string; title: string; body: string }
type SearchResponse =
  | { success: true; items: Note[] }
  | { success: false; code?: string; error: string }
type SearchError = {
  type: 'error'
  title: string
  description: string
  reload?: boolean
}

export type SearchState =
  | { type: 'ready' | 'pending' }
  | { type: 'results'; items: Note[] }
  | SearchError

const changedRoute: SearchError = {
  type: 'error',
  title: 'Couldn’t verify the selected agent',
  description: 'Reload the agent list and choose the agent again.',
  reload: true,
}

function brainBroError(
  response: Extract<SearchResponse, { success: false }>,
): SearchError {
  // Agent and Desktop installs can be updated independently. Recognize the
  // previous handler's fixed messages while never rendering remote error text.
  switch (response.code ?? response.error) {
    case 'recall_blocked':
      return {
        type: 'error',
        title: 'Memory recall is blocked',
        description:
          'Ask the agent administrator to reconcile local and BrainBro memory before searching again.',
      }
    case 'configuration':
    case "Configure BrainBro in this profile's .env.":
      return {
        type: 'error',
        title: 'BrainBro needs to be set up',
        description:
          'In this agent’s settings, open Memory → BrainBro → Full config, then search again.',
      }
    case 'profile_scope':
    case 'This Hermes profile could not be verified.':
      return changedRoute
    case 'invalid_arguments':
    case 'Enter a search query of 1–500 characters.':
      return {
        type: 'error',
        title: 'Check the search text',
        description:
          'Enter a phrase between 1 and 500 characters and try again.',
      }
    default:
      return {
        type: 'error',
        title: 'BrainBro couldn’t search this collection',
        description: describeError(
          response.code,
          'Check the BrainBro connection and token in this agent’s Memory settings, then try again.',
        ),
      }
  }
}

function gatewayError(error: unknown): SearchError {
  const message = error instanceof Error ? error.message : ''
  if (/32601|unknown method|method not found|plugin-rpc-v1/i.test(message)) {
    return {
      type: 'error',
      title: 'BrainBro search is unavailable on this agent',
      description:
        'Install or update the BrainBro agent plugin, enable it, and restart the agent’s gateway.',
    }
  }
  if (
    /\b401\b|\b403\b|permission.denied|unauthori[sz]ed|forbidden/i.test(message)
  ) {
    return {
      type: 'error',
      title: 'Hermes denied access to this agent',
      description:
        'Check your connection permissions in Hermes Desktop and try again.',
    }
  }
  if (/timed? ?out|deadline/i.test(message)) {
    return {
      type: 'error',
      title: 'The agent took too long to respond',
      description:
        'Check that the agent is connected, then submit your search again.',
    }
  }
  return {
    type: 'error',
    title: 'Couldn’t reach the agent',
    description:
      'Check the agent’s connection in Hermes Desktop, then try searching again.',
  }
}

export async function searchAgent(
  route: ProfileRoute,
  query: string,
  current: () => boolean,
): Promise<SearchState | undefined> {
  try {
    const response = await requestAgent<SearchResponse>(
      route,
      'search',
      { query },
      current,
    )
    if (!response) return
    return response.success
      ? { type: 'results', items: response.items }
      : brainBroError(response)
  } catch (error) {
    return error instanceof AgentRouteChanged
      ? changedRoute
      : gatewayError(error)
  }
}
