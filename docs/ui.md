# Studio UI and design system

Studio is a local application, not a marketing website. The layout draws on the Catppuccin palettes and compact dashboard design: compact fixed chrome, restrained surface layering, small rounded modular cards, icon-led navigation and quiet pastel accents. Workflow-specific information replaces the smart-home controls. The interface is designed around workflow creation and execution.

## Navigation

| View | Purpose |
|---|---|
| Overview | Live workspace indicators, input, objective, output, quick start, saved workflows and recent execution results |
| Workflow studio | Visual node editor, grouped actions, node library, typed connections and inspector |
| Automations | Worker control, schedule/file triggers, enable/disable and execution attempts |
| Executions | Run history, per-node results, recovery and artifact previews |
| Data & artifacts | Completed immutable artifacts and a dedicated verified-content preview |
| Local AI | Detected hardware, managed installation, existing runtimes, capability testing and model inventory |
| Memory | Scoped memory query and entry controls |
| Settings | System health, storage, backup, palette previews and persisted preferences |

## Styling

- Mocha is the default. Macchiato, Frappé and Latte use the same semantic CSS roles. Text, muted text, surfaces, borders, node colours and status colours change together. Latte uses darker semantic colours for legibility.
- Local system fonts, native controls, locally authored outline SVG symbols; no remote assets, new runtime libraries or icon packs.
- Cards and empty states communicate real data or absence of data. Overview metrics are derived from the current draft, configured inference connections and execution/worker status. Recent execution segments show returned run statuses, not simulated performance graphs.
- At desktop widths, the sidebar can collapse. The Overview uses three independent columns when there is sufficient width and two at intermediate widths. Other screens use compact panels and independent columns where appropriate. Below 760 px, a toggleable navigation drawer, single-column content and horizontally scrollable graph actions keep the workspace usable. The graph supports zoom, pan and Fit rather than forcing a large canvas into a tiny screen.
- Focus indicators, explicit accessible form labels, current-page navigation states, accessible drawer controls, Escape to close, reduced-motion preferences and colour-independent status labels are included. These are accessibility improvements, not a formal WCAG compliance certification.

## Implementation

`src/agentic_pipeline/web/index.html` defines the application shell; `style.css` is the central semantic design system. `frontend/src/app.ts` owns navigation, view composition, control helpers and local SVG icons. `frontend/src/graph.ts` retains typed connection and adjacency logic. The shipped `app.js` and `graph.js` are built from TypeScript. All graph geometry remains consistent with the editor's existing port coordinates.

The redesign retains the current API routes, input validation, security policy, workflows, journal schema, and storage/provider contracts. Navigation display names changed from Home to Overview and Connections to Local AI. No new third-party runtime dependency is required.

## Optional browser fixture

A developer-provided Chromium executable and Playwright can run the isolated offline rendering checks:

```sh
python frontend/tests/browser_smoke.py --chromium /path/to/chromium --screenshots /path/to/screenshots
```

The fixture loads the actual bundled HTML/CSS/JavaScript and uses an isolated temporary workspace and direct backend service bridge. No network or real model is used. It checks DOM rendering and interactions independently of the transport. It does not verify browser HTTP authentication, CSP, OS/browser compatibility, live model installation or production deployment. Normal user launches still require a supported patched runtime.

See the [screenshot gallery](screenshots.md) for actual desktop and mobile renders.

## Local operation

Studio is available only on the local computer. Saved JSON and TOML definitions in the top level of `pipelines/` appear on Overview alongside Studio documents. Opening a plain definition validates it and creates a visual layout without changing the source file. Closing Studio stops new automation claims and lets active work finish before disposing the managed runtime.
