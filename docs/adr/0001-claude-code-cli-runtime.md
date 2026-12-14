# Claude Code CLI is the only LLM runtime

Every model call runs through the candidate's own Claude Code, as `claude -p` on their machine, with whatever authentication their Claude Code already has. By default that is their Pro/Max subscription. `claude -p` prefers `ANTHROPIC_API_KEY` when it is set, so API-key billing works with no extra code. We do not call the Messages API, Agent SDK or other LLM providers directly. The audience already uses Claude Code, the subscription adds no separate bill, and Claude in Chrome, which future browser sources need, works only with a subscription login.

## Consequences

- Deterministic work is plain Python that the agent calls through Bash: polling sources, deduplication, hard conditions, sending the digest. The models only triage, score and, later, read pages in the browser.
- Anthropic's terms say Pro/Max limits assume "ordinary, individual usage" and forbid routing requests through plan credentials "on behalf of their users". The tool is never a hosted service. It runs the candidate's own login locally for their own job search, and the README says so.
- `--bare` would isolate a run from the candidate's global skills, plugins and hooks, but it does not read a subscription login. Isolation is limited to `--strict-mcp-config` and similar flags.
- Browser sources do not work under API-key authentication.
