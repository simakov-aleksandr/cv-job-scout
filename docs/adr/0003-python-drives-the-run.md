# Python drives the run, with vacancy statuses in SQLite as the queue

A run is driven by plain Python. It collects vacancies, applies hard conditions and deduplication, and splits what is left into batches. For each batch it calls a separate tool-less `claude -p` with a system prompt, a model and a JSON schema, then validates the answer, records it and sends the digest. An LLM orchestrator does not drive the run, the way the predecessor project's `run.md` agent did. A vacancy's status (new, triaged, scored, sent, carried over) is the queue. An interrupted run resumes because the next run picks up whatever is left in an intermediate status. Concurrency and retries are plain code.

## Considered Options

- **LLM orchestrator** (the predecessor's approach). It patched results by hand, which caused scored duplicates. It hit the subagent concurrency cap and needed path permission rules and `dontAsk`.
- **Claude Agent SDK.** Anthropic asks products built on it to use API keys, which conflicts with subscription-by-default (ADR 0001).
- **Durable-workflow engines** (DBOS, Prefect) and graph runners (LangGraph, pydantic-graph). The hard state of a run, meaning which vacancies are seen, triaged or carried over, is domain state that must live in our database anyway. An engine would keep a second copy of it in its own checkpoints. Temporal, Dagster, Airflow and Celery need a server, a daemon or a broker, which is the wrong scale for a CLI on a laptop.
