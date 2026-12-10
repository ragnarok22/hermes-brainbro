// Disk plugins ship a single ESM bundle; these rules are scoped to the page.
export const notebookStyles = `
  .bb-notebook {
    --bb-ink: var(--ui-text-primary, var(--foreground));
    --bb-muted: var(--ui-text-secondary, var(--muted-foreground));
    --bb-rule: var(--ui-stroke-primary, var(--border));
    --bb-accent: var(--ui-accent, var(--primary));
    --bb-paper: var(--ui-bg-card, var(--card));
    min-width: 0;
    color: var(--bb-ink);
    container-type: inline-size;
  }

  .bb-notebook-bar,
  .bb-notebook-brand,
  .bb-notebook-agents,
  .bb-notebook-picker {
    display: flex;
    align-items: center;
    gap: .625rem;
    min-width: 0;
  }

  .bb-notebook-bar {
    flex-wrap: wrap;
    justify-content: space-between;
    padding: .625rem 1rem;
    border-bottom: 1px solid var(--bb-rule);
    background: var(--ui-bg-chrome, var(--background));
    font-size: .875rem;
  }

  .bb-notebook-brand > :first-child {
    color: var(--bb-accent);
  }

  .bb-notebook-picker span {
    color: var(--bb-muted);
    flex: none;
  }

  .bb-notebook-picker select {
    min-width: 0;
    width: 12rem;
    max-width: 100%;
    min-height: 2.25rem;
    padding: .25rem .5rem;
    color: var(--bb-ink);
    background: var(--ui-bg-elevated, var(--background));
    border: 1px solid var(--bb-rule);
    border-radius: .5rem;
    font: inherit;
    text-overflow: ellipsis;
  }

  .bb-notebook-picker select:focus-visible,
  .bb-notebook :is(button, input):focus-visible {
    outline: 2px solid var(--bb-accent);
    outline-offset: 2px;
  }

  .bb-notebook-page {
    width: 100%;
    max-width: 49rem;
    margin: 0 auto;
    padding: clamp(1rem, 5cqw, 3rem);
    display: grid;
    gap: 1.75rem;
  }

  .bb-notebook-cover {
    min-width: 0;
    padding: clamp(1rem, 4cqw, 2rem);
    border: 1px solid var(--bb-rule);
    border-top: 3px solid color-mix(in srgb, var(--bb-accent) 65%, var(--bb-rule));
    border-radius: .75rem;
    background: var(--bb-paper);
    background-image: radial-gradient(ellipse at top left, color-mix(in srgb, var(--bb-accent) 9%, transparent), transparent 65%);
  }

  .bb-notebook-emblem {
    display: grid;
    place-items: center;
    width: 2.75rem;
    height: 2.75rem;
    margin-bottom: .875rem;
    color: var(--bb-accent);
    background: color-mix(in srgb, var(--bb-accent) 12%, var(--bb-paper));
    border-radius: .625rem;
  }

  .bb-notebook-cover h1 {
    font: 500 clamp(1.85rem, 6cqw, 2.65rem)/1.1 "Iowan Old Style", "Palatino Linotype", Georgia, serif;
    letter-spacing: -.035em;
    margin: 0;
  }

  .bb-notebook-intro,
  .bb-notebook-hint,
  .bb-notebook-progress,
  .bb-notebook-result-count,
  .bb-notebook-state p {
    color: var(--bb-muted);
    font-size: .875rem;
    line-height: 1.55;
    overflow-wrap: anywhere;
  }

  .bb-notebook-intro { margin: .625rem 0 1.5rem; }

  .bb-notebook-form label {
    display: block;
    font-size: .875rem;
    font-weight: 600;
  }

  .bb-notebook-controls {
    display: flex;
    gap: .625rem;
    margin: .375rem 0 .625rem;
  }

  .bb-notebook-controls input {
    flex: 1;
    min-width: 0;
    min-height: 2.625rem;
  }

  .bb-notebook-controls button {
    flex: none;
    min-width: 6rem;
  }

  .bb-notebook-hint,
  .bb-notebook-progress { margin: 0; }

  .bb-notebook-hint strong { color: var(--bb-ink); }

  .bb-notebook-announcement {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }

  .bb-notebook-state,
  .bb-notebook-roster-error {
    padding: 1rem;
    background: var(--bb-paper);
    border: 1px solid var(--bb-rule);
    border-radius: .5rem;
  }

  .bb-notebook-roster-error { margin: .75rem 1rem 0; }
  .bb-notebook-state button { margin-top: .75rem; }

  .bb-notebook-diagnostics { padding-block-start: 0; }
  .bb-notebook-bar + .bb-notebook-diagnostics { padding-block-start: 1rem; }
  .bb-notebook-diagnostic-summary { display: grid; gap: .375rem; margin: 1rem 0 0; }
  .bb-notebook-diagnostic-summary div {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    column-gap: 1rem;
    font-size: .875rem;
  }
  .bb-notebook-diagnostic-summary dt { color: var(--bb-muted); }
  .bb-notebook-diagnostic-summary dd { margin: 0; }
  .bb-notebook-diagnostic-actions { display: flex; flex-wrap: wrap; gap: .5rem; }

  .bb-notebook-state h2,
  .bb-notebook-results-heading {
    margin: 0;
    font-size: 1rem;
    font-weight: 650;
  }

  .bb-notebook-state p,
  .bb-notebook-result-count { margin: .25rem 0 0; }

  .bb-notebook-notes {
    display: grid;
    min-width: 0;
    gap: .625rem;
    padding: 0;
    margin: .875rem 0 0;
    list-style: none;
  }

  .bb-notebook-note {
    min-width: 0;
    padding: .875rem 1rem;
    border: 1px solid var(--bb-rule);
    border-inline-start: 2px solid color-mix(in srgb, var(--bb-accent) 50%, var(--bb-rule));
    border-radius: .5rem;
    background: var(--bb-paper);
  }

  .bb-notebook-note h3 {
    margin: 0;
    font-size: .9375rem;
    font-weight: 650;
    overflow-wrap: anywhere;
  }

  .bb-notebook-excerpt {
    margin: .375rem 0 0;
    color: var(--bb-muted);
    font-size: .875rem;
    line-height: 1.6;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  .bb-notebook-note button { margin-top: .375rem; }

  .bb-notebook-field { margin-block: 1rem; }
  .bb-notebook-editor {
    display: grid;
    gap: .625rem;
    margin-block: 1rem;
    padding: .875rem;
    border: 1px solid var(--bb-rule);
    border-radius: .5rem;
  }
  .bb-notebook-editor h3 { font-weight: 600; font-size: .875rem; margin: 0; }
  .bb-notebook-editor label:not(.bb-notebook-picker) {
    display: grid;
    gap: .25rem;
    font-size: .875rem;
  }
  .bb-notebook-editor textarea {
    width: 100%;
    resize: vertical;
    min-height: 8rem;
    padding: .625rem;
    color: var(--bb-ink);
    background: var(--ui-bg-elevated, var(--background));
    border: 1px solid var(--bb-rule);
    border-radius: .5rem;
    font: inherit;
  }
  .bb-notebook-editor select { max-width: 100%; }

  @container (max-width: 28rem) {
    .bb-notebook-agents { width: 100%; }
    .bb-notebook-picker { flex: 1; }
    .bb-notebook-picker select { flex: 1; }
    .bb-notebook-controls { flex-wrap: wrap; }
    .bb-notebook-controls input { flex-basis: 100%; }
    .bb-notebook-controls button { margin-inline-start: auto; }
  }
`
