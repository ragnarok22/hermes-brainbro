// Disk plugins ship a single ESM bundle; keep these rules scoped to BrainBro.
export const notebookStyles = `
  .bb-notebook {
    --bb-ink: var(--ui-text-primary, var(--foreground));
    --bb-muted: var(--ui-text-secondary, var(--muted-foreground));
    --bb-rule: var(--ui-stroke-secondary, var(--border));
    --bb-accent: var(--ui-accent, var(--primary));
    --bb-paper: var(--ui-bg-card, var(--card));
    --bb-chrome: var(--ui-bg-chrome, var(--background));
    --bb-active: color-mix(in srgb, var(--bb-accent) 12%, var(--bb-chrome));
    display: flex;
    flex-direction: column;
    width: 100%;
    height: 100%;
    min-height: 0;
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
    flex: none;
    flex-wrap: wrap;
    justify-content: space-between;
    padding: .625rem 1rem;
    border-bottom: 1px solid var(--bb-rule);
    background: var(--bb-chrome);
    font-size: .8125rem;
  }

  .bb-notebook-brand-icon {
    display: grid;
    place-items: center;
    width: 2.125rem;
    height: 2.125rem;
    color: var(--bb-accent);
    background: var(--bb-active);
    border-radius: .5rem;
  }

  .bb-notebook-brand strong { display: block; font-size: .9375rem; }
  .bb-notebook-brand div > span { display: block; font-size: .6875rem; }
  .bb-notebook-brand div > span,
  .bb-notebook-picker span { color: var(--bb-muted); }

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

  .bb-notebook :is(button, input, select, textarea, summary, .bb-notebook-inspector):focus-visible {
    outline: 2px solid var(--bb-accent);
    outline-offset: 2px;
  }

  .bb-notebook-layout { display: flex; flex: 1; min-height: 0; min-width: 0; }

  .bb-notebook-nav {
    display: flex;
    flex: none;
    flex-direction: column;
    width: 11.5rem;
    gap: .5rem;
    padding: 1rem .625rem .625rem;
    overflow-y: auto;
    background: var(--bb-chrome);
    border-inline-end: 1px solid var(--bb-rule);
  }

  .bb-notebook-nav-caption {
    margin: 0;
    padding-inline: .625rem;
    color: var(--bb-muted);
    font-size: .6875rem;
    font-weight: 600;
    letter-spacing: .075em;
    text-transform: uppercase;
  }

  .bb-notebook-nav-items { display: grid; gap: .25rem; }
  .bb-notebook-nav .bb-notebook-nav-button,
  .bb-notebook-nav .bb-notebook-nav-toggle {
    position: relative;
    justify-content: flex-start;
    gap: .5rem;
    width: 100%;
    height: auto;
    min-height: 2.25rem;
    padding: .375rem .625rem;
    border-radius: .4375rem;
    font-size: .8125rem;
  }

  .bb-notebook-nav-icon { display: inline-flex; color: var(--bb-muted); }
  .bb-notebook-nav-button[aria-current="page"] {
    background: var(--bb-active);
    color: var(--bb-ink);
    font-weight: 650;
  }
  .bb-notebook-nav-button[aria-current="page"] .bb-notebook-nav-icon { color: var(--bb-accent); }
  .bb-notebook-nav-button[aria-current="page"]::before {
    content: "";
    position: absolute;
    inset-block: .5rem;
    inset-inline-start: 0;
    width: 2px;
    border-radius: 2px;
    background: var(--bb-accent);
  }

  .bb-notebook-nav .bb-notebook-nav-toggle {
    margin-top: auto;
    color: var(--bb-muted);
  }

  @container (width > 42rem) {
    .bb-notebook-nav[data-collapsed="true"] { width: 3.25rem; padding-inline: .375rem; }
    .bb-notebook-nav[data-collapsed="true"] :is(.bb-notebook-nav-label, .bb-notebook-nav-caption) {
      display: none;
    }
    .bb-notebook-nav[data-collapsed="true"] button {
      justify-content: center;
      padding-inline: .25rem;
    }
  }

  .bb-notebook-workspace { flex: 1; min-height: 0; min-width: 0; }
  .bb-notebook-pane { height: 100%; }

  .bb-notebook-page {
    width: 100%;
    max-width: 78rem;
    min-width: 0;
    margin-inline: auto;
    padding: clamp(1rem, 3cqw, 2rem);
    display: grid;
    gap: 1rem;
    container: bb-workspace / inline-size;
  }

  .bb-notebook-heading {
    padding-bottom: .875rem;
    border-bottom: 1px solid var(--bb-rule);
  }

  .bb-notebook-heading h1 {
    margin: 0;
    font-size: clamp(1.5rem, 3cqw, 2rem);
    font-weight: 650;
    line-height: 1.12;
    letter-spacing: -.035em;
  }

  .bb-notebook-heading p,
  .bb-notebook-state p,
  .bb-notebook-hint,
  .bb-notebook-excerpt {
    margin: .375rem 0 0;
    color: var(--bb-muted);
    font-size: .875rem;
    line-height: 1.55;
    overflow-wrap: anywhere;
  }

  .bb-notebook-state,
  .bb-notebook-roster-error {
    min-width: 0;
    margin: 0;
    padding: 1rem;
    background: var(--bb-paper);
    border: 1px solid var(--bb-rule);
    border-radius: .625rem;
  }

  .bb-notebook-state h2,
  .bb-notebook-section-heading h2 {
    margin: 0;
    font-size: .9375rem;
    font-weight: 650;
  }

  .bb-notebook-state > button { margin-top: .75rem; }

  .bb-notebook-search .bb-notebook-form { max-width: 54rem; }
  .bb-notebook-form label { font-size: .875rem; font-weight: 600; }
  .bb-notebook-controls { display: flex; gap: .625rem; margin: .375rem 0 .625rem; }
  .bb-notebook-controls input { flex: 1; min-width: 0; min-height: 2.5rem; }
  .bb-notebook-controls button { flex: none; min-height: 2.5rem; min-width: 6rem; }
  .bb-notebook-hint strong { color: var(--bb-ink); }

  .bb-notebook-announcement {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }

  .bb-notebook-section-heading,
  .bb-notebook-actions,
  .bb-notebook-collection-toolbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: .5rem;
  }

  .bb-notebook-section-heading { justify-content: space-between; }
  .bb-notebook-state > .bb-notebook-actions,
  .bb-notebook-notes + .bb-notebook-actions { margin-top: .75rem; }
  .bb-notebook-count {
    padding: .125rem .5rem;
    color: var(--bb-muted);
    border: 1px solid var(--bb-rule);
    border-radius: 1rem;
    font-size: .75rem;
    font-variant-numeric: tabular-nums;
  }

  .bb-notebook-metrics {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 9.5rem), 1fr));
    gap: .5rem;
    margin: .875rem 0 0;
  }
  .bb-notebook-metrics div {
    padding: .625rem .75rem;
    border: 1px solid var(--bb-rule);
    border-radius: .4375rem;
    font-size: .8125rem;
    overflow-wrap: anywhere;
  }
  .bb-notebook-metrics dt { color: var(--bb-muted); font-size: .75rem; }
  .bb-notebook-metrics dd { margin: .25rem 0 0; font-weight: 600; font-variant-numeric: tabular-nums; }

  .bb-notebook-notes {
    display: grid;
    min-width: 0;
    gap: .5rem;
    padding: 0;
    margin: .75rem 0 0;
    list-style: none;
  }

  .bb-notebook-note {
    min-width: 0;
    padding: .75rem 1rem;
    border: 1px solid var(--bb-rule);
    border-radius: .5rem;
    background: var(--bb-paper);
  }

  .bb-notebook-note h3 {
    margin: 0;
    font-size: .9375rem;
    font-weight: 650;
    overflow-wrap: anywhere;
  }

  .bb-notebook-excerpt { white-space: pre-wrap; }
  .bb-files { margin: .75rem 0 0; padding: 0; list-style: none; display: grid; gap: .375rem; }
  .bb-files li {
    display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: .625rem;
    align-items: center; padding: .5rem; background: var(--bb-chrome);
    border: 1px solid var(--bb-rule); border-radius: .5rem;
  }
  .bb-file-icon {
    display: grid; place-items: center; color: var(--bb-accent); background: var(--bb-active);
    width: 2.25rem; height: 2.5rem; border-radius: .25rem .625rem .25rem .25rem;
  }
  .bb-files strong { display: block; font-size: .8125rem; overflow-wrap: anywhere; }
  .bb-files small {
    display: block; margin-top: .125rem; font-size: .75rem; font-variant-numeric: tabular-nums;
    color: var(--bb-muted);
  }
  .bb-notebook-note[data-selected="true"] {
    border-color: color-mix(in srgb, var(--bb-accent) 55%, var(--bb-rule));
  }
  .bb-notebook-note > button { margin-top: .375rem; }
  .bb-notebook-collection-toolbar { justify-content: space-between; margin-top: .75rem; }
  .bb-tree { margin-top: .75rem; font-size: .8125rem; }
  .bb-tree button {
    display: flex; align-items: center; gap: .5rem; min-width: 0;
    background: transparent; border: 0; color: inherit; font: inherit;
    text-align: start; padding: .375rem; border-radius: .3rem; cursor: pointer;
  }
  .bb-tree button:disabled { cursor: default; opacity: .7; }
  .bb-tree button:hover:enabled { background: var(--bb-active); }
  .bb-tree-path {
    display: flex; flex-wrap: wrap; align-items: center; gap: .25rem;
    padding: 0 .25rem .5rem; color: var(--bb-muted); overflow-wrap: anywhere;
  }
  .bb-tree-path strong { color: var(--bb-ink); }
  .bb-tree-branches {
    max-height: 16rem; overflow: auto; padding: .375rem;
    border-block: 1px solid var(--bb-rule); background: var(--bb-chrome);
  }
  .bb-tree ul { list-style: none; margin: 0; padding: 0; }
  .bb-tree ul ul { margin-inline-start: .875rem; padding-inline-start: .5rem; border-inline-start: 1px solid var(--bb-rule); }
  .bb-tree-row {
    display: grid; grid-template-columns: 1.75rem 1fr; align-items: center;
    min-width: 12rem; border-radius: .375rem; color: var(--bb-muted);
  }
  .bb-tree-row button:last-child { min-height: 2rem; overflow-wrap: anywhere; }
  .bb-tree-row[data-selected="true"] {
    color: var(--bb-ink); background: var(--bb-active); font-weight: 600;
    box-shadow: inset 2px 0 var(--bb-accent);
  }
  .bb-tree-row small { color: var(--bb-accent); font-weight: 600; }
  .bb-tree-count { margin-inline-start: auto; font-variant-numeric: tabular-nums; color: var(--bb-muted); }

  .bb-notebook-collection-layout {
    display: grid;
    align-items: start;
    gap: 1rem;
    min-width: 0;
  }

  @container bb-workspace (width >= 48rem) {
    .bb-notebook-collection-layout[data-split="true"] {
      grid-template-columns: minmax(0, 1fr) minmax(19rem, .85fr);
    }
  }

  .bb-notebook-inspector { display: grid; min-width: 0; gap: .75rem; border-radius: .5rem; }
  .bb-notebook-inspector .bb-notebook-note { border-block-start: 2px solid var(--bb-accent); }
  .bb-notebook-note .bb-notebook-actions { margin-top: .75rem; }
  .bb-history { margin-top: .875rem; padding-top: .5rem; border-top: 1px solid var(--bb-rule); }
  .bb-history ol { list-style: none; margin: .375rem 0; padding: 0; }
  .bb-history li { position: relative; border-inline-start: 1px solid var(--bb-rule); margin-inline-start: .375rem; }
  .bb-history li::before {
    content: ''; position: absolute; inset: 1rem auto auto -.25rem;
    width: .4375rem; height: .4375rem; border-radius: 50%; background: var(--bb-muted);
  }
  .bb-history li:has([aria-pressed="true"])::before { background: var(--bb-accent); }
  .bb-history li button {
    display: grid; gap: .25rem; width: 100%; padding: .5rem .875rem; border: 0;
    background: transparent; color: var(--bb-ink); text-align: start; cursor: pointer;
    font-size: .8125rem; overflow-wrap: anywhere;
  }
  .bb-history li button:hover, .bb-history li button[aria-pressed="true"] { background: var(--bb-active); }
  .bb-history small { color: var(--bb-muted); font-size: .75rem; overflow-wrap: anywhere; }
  .bb-history > section { margin-top: .875rem; }
  .bb-comparison {
    margin-top: .5rem; display: grid; gap: .625rem;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr));
  }
  .bb-comparison section {
    padding: .625rem; background: var(--bb-chrome); border-top: 2px solid var(--bb-rule);
    overflow: auto; max-height: 24rem; overflow-wrap: anywhere;
  }
  .bb-comparison section:first-child { border-color: var(--bb-accent); }
  .bb-comparison h4 { font-size: .875rem; margin: .5rem 0; }

  .bb-notebook-disclosure {
    margin-top: .75rem;
    color: var(--bb-muted);
    font-size: .8125rem;
  }
  .bb-notebook-disclosure summary { width: fit-content; cursor: pointer; }
  .bb-notebook-disclosure[open] summary { margin-bottom: .5rem; }

  .bb-notebook-editor {
    display: grid;
    gap: .625rem;
    min-width: 0;
    padding: .875rem;
    border: 1px solid var(--bb-rule);
    border-radius: .5rem;
    background: var(--bb-paper);
  }
  .bb-notebook-editor h3 { margin: 0; font-size: .9375rem; font-weight: 650; }
  .bb-notebook-editor label:not(.bb-notebook-picker) { display: grid; gap: .25rem; font-size: .875rem; }
  .bb-notebook-editor .bb-notebook-picker { flex-wrap: wrap; }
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

  @container (width <= 42rem) {
    .bb-notebook-layout { flex-direction: column; }
    .bb-notebook-nav {
      width: 100%;
      padding: .375rem .625rem;
      border-inline-end: 0;
      border-bottom: 1px solid var(--bb-rule);
    }
    .bb-notebook-nav-items { display: flex; flex-wrap: wrap; }
    .bb-notebook-nav .bb-notebook-nav-button { width: auto; }
    .bb-notebook-nav :is(.bb-notebook-nav-caption, .bb-notebook-nav-toggle) { display: none; }
  }

  @container (width <= 29rem) {
    .bb-notebook-agents { width: 100%; }
    .bb-notebook-picker { flex: 1; }
    .bb-notebook-picker select { flex: 1; }
    .bb-notebook-controls { flex-wrap: wrap; }
    .bb-notebook-controls input { flex-basis: 100%; }
    .bb-notebook-controls button { margin-inline-start: auto; }
  }
`
