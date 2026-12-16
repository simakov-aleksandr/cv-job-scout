---
name: setup
description: Set up a cv-job-scout workspace from your resumes to scheduled digests, or edit one section of an existing workspace.
disable-model-invocation: true
---

# Set up cv-job-scout

Take the candidate, the person whose job search this is, from nothing to a workspace that sends them digests on a schedule. You interview, propose and write files. The `cv-job-scout` command does the rest: checking sources, sending messages, running and scheduling.

## Throughout

- **Show, then write.** Show the candidate the full text of every file before you write it, and write it once they agree. For an edit, show the changed part.
- Ask about one topic at a time, and only what the resumes and earlier answers leave open.
- Pass the workspace's absolute path to every command that works on one, as `--workspace "<path>"`.
- The comments in `profile.toml`, `sources.toml` and `cv-job-scout.toml` define every field. Read a file before you fill it in, and keep its comments.
- A command that fails prints why. Fix the cause with the candidate and run it again before you move on.

## Choose the path

A folder with `cv-job-scout.toml` is a workspace. Look in the current folder, then in `~/cv-job-scout`.

- **Found**: name the folder, and ask whether to edit it or create another one. To edit, go to [Edit a workspace](#edit-a-workspace).
- **Not found**: ask whether they already have a workspace in another folder. If they do, edit that one.
- **There is none, or the candidate wants another**: follow the steps below in order.

## 1. Prerequisites

Run `cv-job-scout --version` and `claude auth status`.

- No `cv-job-scout`: offer to run `uv tool install git+https://github.com/simakov-aleksandr/cv-job-scout`. If the shell still does not find it, `uv tool update-shell` puts it on `PATH` for new terminals.
- `claude` not logged in: ask the candidate to run `claude auth login` in a terminal.

Done when the first prints a version and the second says `"loggedIn": true`.

## 2. Workspace

Propose the current folder if it is empty, otherwise `~/cv-job-scout`. On macOS the folder must be outside `~/Desktop` and `~/Documents`, which scheduled runs cannot read. Once the candidate agrees, run `cv-job-scout init "<path>"`.

Done when `init` has listed what it created, with no warning.

## 3. Resumes

Ask for every resume the candidate sends out, as PDF paths or pasted text. For each one:

1. Read it and turn it into Markdown. Keep its wording, language and every fact: the models judge vacancies by this text. Leave out page numbers and other layout leftovers.
2. Propose a `name` such as `backend-en`, its `language`, and `roles`: one line on the roles it is for. With several resumes, `roles` must tell them apart, because the digest recommends one per vacancy.
3. Write it to `resumes/<name>.md`.

Done when every resume has a file and an agreed name, language and roles. They go into `profile.toml` in the next step.

## 4. Candidate profile

1. **Draft** `[candidate]` from the resumes: level, stack, years of experience, domains.
2. **Interview** for what resumes do not say:
   - where they live, where they may work without sponsorship, and whether they would relocate;
   - workplace types they accept: remote, hybrid, onsite;
   - time zones they can work in;
   - employment types, such as full-time or contract;
   - the lowest salary they accept, with its currency, per month or per year. They may decline to set one;
   - domains they do not want to work in.
3. **Propose the rules** that drop vacancies, and say for each which answer it comes from:
   - `[hard_conditions]` drop a vacancy without a model reading it, so a wrong one hides good vacancies unseen. Use them for what a title, a company name, a salary or a workplace type settles alone.
   - `[[rejection_reasons]]` are for what takes reading the text, such as work authorization, relocation, a required language, the employment type or an unwanted domain. Write each `description` so that a reader who knows only the candidate profile could apply it.
   - `[currency_rates]`, if there is a salary floor: look up approximate rates into its currency on the web for the common ones among USD, EUR, GBP, CHF, CAD, AUD, PLN and others in the candidate's market. Set `currency_margin = 0.1` in `[hard_conditions]`.
4. Write `profile.toml` with the `[[resumes]]` from step 3, and run `cv-job-scout validate`.

Done when the candidate has confirmed every rule and `validate` finds no problems.

## 5. Sources

### Companies

Ask for the companies they want to work at and the ones they have already applied to. Take every company on both lists through this lookup:

1. **Dataset.** Search the ATS boards dataset, with the name URL-encoded:

   ```sh
   curl -s "https://datasets-server.huggingface.co/search?dataset=storesignalhq%2Fats-job-boards&config=default&split=train&query=<company>&length=10"
   ```

   The search is fuzzy and ranks other companies too. A row is a hit when its `company_name` or `slug` is this company. If the name is common, open `board_url` to make sure. Its link is `board_url`.

2. **Career page.** Without a hit, find the company's own career page on the web. Fetch its HTML with `curl -sL` and look for links, iframes and scripts that point to an ATS. Also try the link of one vacancy: a careers site on the company's own domain is recognized by it.

3. **Add.** Show the candidate the links found, and for each one they confirm run `cv-job-scout sources add "<link>" --company "<company>"`.
   - The board answers but has no vacancies now: add it with `--force`, so that future ones are seen.
   - The link is not a board of a supported ATS, or does not answer: go on to the career page if you have not yet. Otherwise the company is a miss.

4. **Miss.** Put the company in `sources-pending.md` with the URL of its career page, so that it is not lost:

   ```markdown
   # Companies without a supported board

   cv-job-scout does not read these. Check them by hand.

   - Acme: https://acme.example/careers
   ```

   If you cannot find a career page either, write `career page not found` in place of the URL.

### Aggregators

`init` has added Hacker News, Remotive and Himalayas. Propose `params` in `sources.toml` that fit the candidate's roles, if the defaults do not.

### Telegram channels

Offer to add public channels that post vacancies. Run `cv-job-scout sources add "https://t.me/<channel>"` for each one the candidate names.

Done when every company named is in `sources.toml` or `sources-pending.md`, and `validate` finds no problems. Tell the candidate which went where.

## 6. Telegram bot

The bot's token is a password. The candidate puts it into `.env` themselves, and it stays out of this conversation: ask them not to paste it here, and do not read `.env`.

1. If there is no `.env` in the workspace, create it with these two lines, readable only by the candidate (`chmod 600`):

   ```text
   TELEGRAM_BOT_TOKEN=
   TELEGRAM_CHAT_ID=
   ```

2. Give the candidate these steps:
   1. In Telegram, open [@BotFather](https://t.me/BotFather), send `/newbot` and follow it. It answers with the token. Put it into `.env`.
   2. Open the new bot's chat and send it any message.
   3. In a browser, open `https://api.telegram.org/bot<token>/getUpdates` with the token in place of `<token>`. Find `"chat":{"id":` and put the number after it into `.env`. If `result` is empty, send the bot another message and reload.

3. When they say it is done, run `cv-job-scout telegram test`.

Done when the candidate confirms that the test message has arrived.

## 7. First run

Tell the candidate that the run takes several minutes and spends their Claude usage. Then run `cv-job-scout run` in the background, because it can outlast a command's time limit.

A run that prints `Digest:` has finished, even with exit code 1: the `failed:` lines name the sources, model calls or messages that did not work. Tell the candidate about them, and leave a source that failed once to the next run. Run again only if there is no `Digest:` line. If the digest was archived but not sent, fix Telegram with `telegram test`.

Go through the digest with the candidate. If it is empty or off the mark, look at `cv-job-scout stats`:

- A hard condition or a rejection reason dropped too much: offer to fix it in `profile.toml`, then run `cv-job-scout rescore` and `run` again.
- Vacancies were scored but not notified: they are below `threshold` in `cv-job-scout.toml`. A new threshold counts from the next vacancies on.
- Few were collected or triaged: more come with the next runs and with more sources.

Done when a digest has arrived in Telegram. One that says there are no new matches counts. So does an archived one whose sending you have fixed, once the test message arrives.

## 8. Schedule

A scheduled run does not start without the bot's token and chat id in `.env`. If the candidate skipped step 6, return to it first.

Ask when they want digests, in local time. The default is 09:00 and 18:00. For other times, set `times` under `[schedule]` in `cv-job-scout.toml`. Run `cv-job-scout schedule install`, then `cv-job-scout schedule status`.

On Windows, `install` prints steps instead: walk the candidate through them.

Done when `status` shows the times and `Active: yes`, or on Windows when the candidate has added the tasks.

Finish with a summary: the workspace's path, how many boards and channels it reads, what is in `sources-pending.md`, the run times, and that `/cv-job-scout:setup` edits any of it later.

## Edit a workspace

Run `cv-job-scout validate` and tell the candidate about any problems. Then ask which section to edit, and do only that step, starting from what the files already say. `.env` stays unread here too:

| Section | Step | Afterwards |
| --- | --- | --- |
| Resumes | 3, and `[[resumes]]` in `profile.toml` | `validate` |
| Candidate profile | 4 | `validate`, then offer `rescore`: it gives recently dropped vacancies another chance in the next run |
| Sources | 5 | `validate` |
| Telegram bot | 6 | `telegram test` |
| Schedule | 8 | `schedule install` applies the new times |

Done when the step's own criterion holds and the command in the last column succeeds. Then offer another section.
