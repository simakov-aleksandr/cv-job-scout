# cv-job-scout

cv-job-scout finds new vacancies that fit your resumes and sends you the best ones in Telegram. It runs on your own computer, on a schedule, and uses your own Claude Code to read the vacancies.

Each run:

1. collects vacancies from the sources you picked: company boards on 12 applicant tracking systems (ATS), Hacker News "Who is hiring?", Remotive, Himalayas and public Telegram channels;
2. drops the ones that break your hard conditions, such as a salary floor or a stop word in the title, without calling a model;
3. has Claude triage the rest by your own rejection reasons, and drop duplicates of vacancies it has met before;
4. has Claude score what is left from 0 to 100 and pick the resume to send;
5. sends a digest to Telegram and archives it as Markdown.

A digest looks like this (the companies are invented):

> **🟢 88 · [Senior Product Engineer](https://example.com/jobs/1) — Acme**\
> 📄 Resume: fullstack-en\
> 🎯 Why: Strong TypeScript and React match at the right level, in a developer tools company hiring across the EU.\
> 🚩 Flags: Salary not stated
>
> **🟡 74 · [Backend Engineer, Payments](https://example.com/jobs/2) — Globex**\
> 📄 Resume: backend-en\
> 🎯 Why: The Node.js and PostgreSQL work fits, but the role asks for more payments experience than the resumes show.
>
> 6 more below threshold
>
> **⚙️ Service**
>
> - Source failed: greenhouse:initech: HTTP 503
> - Waiting for the next run: 12

The service block appears only when there is something to tell you: a source or a model call that failed, links that could not be read, vacancies left for the next run, or a run unlike the ones before it.

## Your Claude Code, your job search

cv-job-scout runs your own Claude Code locally, under your own login, for your personal job search. It is not a hosted service and never will be one. Do not use it to run job searches for other people on your plan.

Runs count towards your Claude usage. Anthropic says that the advertised limits of its subscription plans "assume ordinary, individual usage", and does not let third-party developers route requests through plan credentials on behalf of their users. Read [Anthropic's legal and compliance page](https://code.claude.com/docs/en/legal-and-compliance) for the current terms. The reasons for this design are in [ADR 0001](docs/adr/0001-claude-code-cli-runtime.md).

Your files stay in a folder on your computer. Your candidate profile and full resumes go to Anthropic with the vacancies to judge. The digest and messages about failed runs go to Telegram. During setup, the names of the companies you list are looked up on Hugging Face and the web.

## Requirements

- [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs the right Python by itself.
- Git.
- [Claude Code](https://code.claude.com/docs/en/setup), logged in with a subscription (`claude auth login`) or using an `ANTHROPIC_API_KEY`. If the key is set, Claude Code uses it instead of the subscription, and you pay API prices.
- A Telegram account. Setup helps you create a bot.

| System | Runs | Schedule |
| --- | --- | --- |
| macOS | yes | launchd, installed for you |
| Linux | yes | systemd user timer, installed for you. Not yet tried on a real machine |
| Windows | the tests pass, but real Claude calls are **untested** | Task Scheduler, by hand. **Untested** |

## Install

Install the command and the Claude Code plugin:

```sh
uv tool install git+https://github.com/simakov-aleksandr/cv-job-scout
claude plugin marketplace add simakov-aleksandr/cv-job-scout
claude plugin install cv-job-scout@cv-job-scout
```

If your shell does not find `cv-job-scout`, run `uv tool update-shell` and open a new terminal.

Then start `claude` in an empty folder and type:

```text
/cv-job-scout:setup
```

It turns your resumes into text, interviews you for the candidate profile, finds the boards of companies you name, helps you create the Telegram bot, does a first run and installs the schedule. It shows you every file before writing it. Run it again later to edit one section.

On macOS, keep the workspace out of `~/Desktop` and `~/Documents`: scheduled runs cannot read them. `~/cv-job-scout` is a good place.

### Without the plugin

1. Run `cv-job-scout init`, which creates `~/cv-job-scout`, and go to that folder.
2. Put your resumes into `resumes/` as Markdown.
3. Fill in `profile.toml` and `sources.toml`. Their comments explain every field.
4. Create a bot with [@BotFather](https://t.me/BotFather) and send the bot any message. Then open `https://api.telegram.org/bot<token>/getUpdates` in a browser: the number after `"chat":{"id":` is your chat id. Put both into `.env` as `TELEGRAM_BOT_TOKEN=<token>` and `TELEGRAM_CHAT_ID=<id>`, one per line.
5. Run `cv-job-scout validate`, `cv-job-scout telegram test`, `cv-job-scout run` and `cv-job-scout schedule install`.

### Update

```sh
uv tool upgrade cv-job-scout
claude plugin marketplace update cv-job-scout
claude plugin update cv-job-scout@cv-job-scout
```

## Commands

| Command | What it does |
| --- | --- |
| `cv-job-scout init [folder]` | Creates a workspace, by default `~/cv-job-scout`. Existing files are left alone |
| `cv-job-scout run` | Collects, evaluates and sends a digest. `--no-send` only archives it, and needs no bot |
| `cv-job-scout validate` | Checks the settings, the candidate profile, the sources and the resumes |
| `cv-job-scout sources add <url>` | Adds a company's board, from a link to it or to any vacancy on it, or a `t.me/<channel>`, after checking that it answers. `--company <name>` sets the employer's name. `--force` adds a source that is empty or does not answer |
| `cv-job-scout rescore` | Gives vacancies dropped lately another chance in the next run. Use it after changing `profile.toml`. `--days <n>` sets how far back to look, 7 by default |
| `cv-job-scout stats` | Shows what the last runs found, dropped and spent. `--runs <n>` sets how many, 10 by default |
| `cv-job-scout telegram test` | Sends a test message to your chat |
| `cv-job-scout schedule install` | Starts the scheduled runs, or applies new times |
| `cv-job-scout schedule status` | Shows what is installed for this workspace |
| `cv-job-scout schedule uninstall` | Stops this workspace's scheduled runs |

Every command except `init` works on the workspace in the current folder, or in the one given with `--workspace <folder>`. `cv-job-scout --version` prints the version, and `--help` works after any command.

Supported boards: Ashby, BambooHR, Breezy, Freshteam, Gem, Greenhouse, Lever, Personio, Recruitee, Rippling, Teamtailor and Workable.

## Workspace

A workspace is one folder with everything about one job search. Two people on one computer can each have their own, with a separate bot and schedule.

```text
cv-job-scout.toml     run settings: models, limits, digest threshold, alerts, schedule
profile.toml          candidate profile, resumes, hard conditions, rejection reasons
sources.toml          boards, aggregators and Telegram channels
sources-pending.md    companies without a supported board, written by setup
resumes/              your resumes as Markdown
prompts/              optional, your versions of the prompts
.env                  the Telegram bot's token and your chat id
digests/              every digest as Markdown
data/                 the database, and the model inputs and outputs of each run
logs/                 cv-job-scout.log, and schedule.log on macOS and Linux
```

`.env`, `resumes/` and `data/` are private. Do not publish the folder.

## Change the prompts

To replace a prompt, put a file of the same name into the workspace's `prompts/`:

| File | What it tells the model |
| --- | --- |
| [`triage.md`](src/cv_job_scout/prompts/triage.md) | Which vacancies to drop, and what counts as a duplicate |
| [`score.md`](src/cv_job_scout/prompts/score.md) | How to score, and which resume to pick |
| [`posts.md`](src/cv_job_scout/prompts/posts.md) | How to find vacancies in Telegram posts |

Start from a copy of the packaged file, because yours replaces it whole. cv-job-scout adds your candidate profile, rejection reasons and resumes after `triage.md` and `score.md` by itself. The answer's format is fixed, so keep the "Answer" section as it is. Updates do not change your copy: compare it with the packaged one now and then.

## Schedule

Runs start at 09:00 and 18:00 local time. To change that, set the times in `cv-job-scout.toml` and run `cv-job-scout schedule install` again:

```toml
[schedule]
times = ["08:30", "19:00"]
```

`schedule install` saves the current `PATH`, so run it again if `claude` or `cv-job-scout` moves. If you use an API key, see [The API key is not used in scheduled runs](#the-api-key-is-not-used-in-scheduled-runs).

### macOS

`schedule install` adds a launchd agent to `~/Library/LaunchAgents`. A run missed while the Mac was asleep starts when it wakes. Installing or uninstalling the schedule stops a run that is in progress. The next run picks up what it left.

### Linux

`schedule install` adds a systemd user service and timer to `~/.config/systemd/user`. A run missed while the computer was off starts later. The timer works only while you are logged in. To run while you are logged out too, turn on lingering once:

```sh
loginctl enable-linger
```

### Windows

> [!WARNING]
> Nobody has tried these steps, or a real Claude call from cv-job-scout, on Windows yet. Please [open an issue](https://github.com/simakov-aleksandr/cv-job-scout/issues) to say how it went.

`schedule install` does not install anything on Windows. It prints the commands for Task Scheduler, with your paths and times filled in:

1. In the workspace, run `cv-job-scout run` once by hand, to see that Claude answers. cv-job-scout needs `claude.exe`, which Claude Code's native installer gives. It cannot start the `claude.cmd` of an npm install.

2. Run `cv-job-scout schedule install`.

3. Open Command Prompt (cmd, not PowerShell) and run the `schtasks /Create` commands it printed. There is one for each time:

   ```bat
   schtasks /Create /F /SC DAILY /ST 09:00 /TN "cv-job-scout.<id> 0900" /TR "\"<path to cv-job-scout.exe>\" run --workspace \"<workspace>\""
   ```

4. Start a task to check it, with the `schtasks /Run` command it printed, and wait for the digest.

Keep the workspace's path short and without `&` or `^`: `/TR` takes about 261 characters, and those two break the command. To change the times or stop the runs, first delete the old tasks in Task Scheduler (`taskschd.msc`). `cv-job-scout schedule status` prints the name they start with.

## Troubleshooting

Start with `cv-job-scout validate` and `logs/cv-job-scout.log`. On macOS and Linux, `logs/schedule.log` has the output of scheduled runs.

### No digest came

A run that fails outright sends a "Run failed" message with the reason, if it can reach Telegram. If there is no message either, run `cv-job-scout schedule status`: on macOS and Linux it should say `Active: yes`, and on Windows it tells you which tasks to look for. Then run `cv-job-scout telegram test`. If it fails, check both values in `.env`, and that you have sent the bot at least one message, because a bot cannot write first. A digest that could not be sent is still in `digests/`.

### The digest is empty

Run `cv-job-scout stats` to see where vacancies go:

- **Dropped by hard conditions or rejection reasons:** loosen them in `profile.toml`, then run `cv-job-scout rescore` and `cv-job-scout run`.
- **Scored but not notified:** they are below `threshold` in `cv-job-scout.toml`. A lower one applies to vacancies scored from then on.
- **Few collected:** add sources.

### `claude` cannot be started, or is not on `PATH`

Check that `claude --version` works in the same terminal, then run `cv-job-scout schedule install` again.

### The model calls stopped at a usage limit

Nothing is lost: the next run continues with the vacancies that are left. To spend less, lower `max_candidates` or choose other models in `cv-job-scout.toml`.

### The API key is not used in scheduled runs

A scheduled run on macOS or Linux does not see variables exported in your shell. Put the key into Claude Code's own settings, `~/.claude/settings.json`. It then applies to all your Claude Code sessions:

```json
{
  "env": {
    "ANTHROPIC_API_KEY": "<your key>"
  }
}
```

### Another run is going in this workspace

Two runs cannot share a workspace. Wait for the first one to finish.

### A source keeps failing

The digest names it and the reason. Open its board in a browser. If the company has moved, add the new board with `cv-job-scout sources add` and delete the old table from `sources.toml`, or set `enabled = false` in it.

## Credits

Setup looks companies up in the [StoreSignal ATS job boards directory](https://huggingface.co/datasets/storesignalhq/ats-job-boards) by StoreSignal ([GitHub](https://github.com/storesignalhq/ats-job-boards)), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). cv-job-scout does not include a copy of it.

## Contributing

Report bugs and suggest features in [GitHub Issues](https://github.com/simakov-aleksandr/cv-job-scout/issues). To work on the code, install [mise](https://mise.jdx.dev/), then run `mise install` and `npm ci`. `mise run check` must pass.

The repository has run configurations for PyCharm (`.run/`) and VS Code (`.vscode/launch.json`). They use a workspace in `.scratch/workspace`, which git ignores. Run `init` once, fill in the files it creates, check them with `validate`, then start `run --no-send`. It calls Claude for real, but sends nothing to Telegram.

## License

[MIT](LICENSE)
