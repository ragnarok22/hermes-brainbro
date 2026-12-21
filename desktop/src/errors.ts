// Keep messages local: a gateway or MCP error may echo credentials or note text.
const messages: Record<string, string> = {
  profile_scope:
    'Could not verify this agent. Reload the agent list and try again.',
  configuration:
    'Configure BrainBro under this agent’s Memory settings, save, and test again.',
  local_state_unavailable:
    'Check disk space and permissions on the agent’s brainbro-memory directory. Keep the queue intact.',
  connection_unverified:
    'Test the connection and check collection access before retrying.',
  recall_only: 'This agent is set to recall only.',
  read_only_token:
    'Check the token’s “Capture” and “Edit and organize” permissions.',
  request_failed:
    'BrainBro could not complete the request. Test the connection before retrying.',
  configuration_changed:
    'BrainBro’s saved settings changed. Reload the agent and test the connection.',
  connection_failed:
    'Cannot reach BrainBro. Check the MCP endpoint, TLS and network.',
  timeout: 'BrainBro timed out. Check the connection and request timeout.',
  rate_limited: 'BrainBro is rate limiting requests. Wait before retrying.',
  authentication_rejected:
    'BrainBro rejected the token. Check the saved token in this agent’s Memory settings.',
  oauth_required:
    'Check this profile’s OAuth connection. Sign in to BrainBro on the agent host.',
  access_denied: 'Check that the token has access to this collection.',
  server_error: 'Check BrainBro server health before retrying.',
  http_error: 'Check the MCP endpoint path and reverse proxy configuration.',
  rpc_error: 'BrainBro rejected the MCP request. Check server compatibility.',
  tool_refused:
    'BrainBro refused the operation. Check permissions and the current note.',
  collection_mismatch:
    'Check access to the saved default collection. Reload collections before trying again.',
  unscoped_credential: 'Use a token restricted to the intended collections.',
  unsupported_feature:
    'Check the BrainBro version and the token’s MCP permissions.',
  invalid_response:
    'Unexpected BrainBro response. Verify any changes before retrying.',
  recall_blocked:
    'Recall is blocked. Review pending changes with the agent administrator.',
  reconciliation_required:
    'Compare the pending change with BrainBro before retrying. Keep the queue intact.',
  credential_changed:
    'The token changed after a write attempt. Verify the original outcome before reconciliation.',
  capture_expired:
    'The 23-hour retry window ended. Check BrainBro for the note before reconciling.',
  clock_changed:
    'The clock moved backwards. Check the agent clock and verify the write in BrainBro.',
  legacy_protocol:
    'Reconcile the previous plugin’s pending writes offline before syncing.',
  user_profile:
    'USER.md stays local. Reconcile this old user-profile write offline.',
}

export function describeError(code: string | undefined, fallback: string) {
  return code && Object.hasOwn(messages, code) ? messages[code] : fallback
}
