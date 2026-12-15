## Agent skills

### Issue tracker

Issues live as local markdown files under `.scratch/<feature-slug>/`, which is gitignored. Outside contributors use GitHub Issues. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default triage roles plus a terminal `done` state, recorded as a `Status:` line. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Checks

Setup: `mise install` installs the tools and the git hooks from `lefthook.yml`; `npm ci` installs commitlint.

After a change, run both hook stages; they must pass:

- `mise exec -- lefthook run pre-commit --all-files`
- `mise exec -- lefthook run pre-push`
