## Agent skills

### Issue tracker

Issues live as local markdown files under `.scratch/<feature-slug>/`, which is gitignored. Outside contributors use GitHub Issues. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default triage roles plus a terminal `done` state, recorded as a `Status:` line. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Checks

Setup: `mise install` installs the tools and the git hooks from `lefthook.yml`; `npm ci` installs commitlint.

After a change, run `mise run check`; it must pass. It runs the commit and push hooks over all files, and CI runs the same command.

After a change to dependencies, also run `mise run check:deps`. It needs the network.

`mise run fix` applies Ruff's safe fixes. Nothing else is fixed automatically.

Never disable a lint rule or skip a hook to get a change through. An exception needs the maintainer's decision. It names one path and one rule and gives the reason. One for a vulnerability also has an `ignoreUntil` date.
