# cv-job-scout

An agent that runs on the candidate's own machine. It finds new vacancies that fit the candidate's resumes, evaluates them and sends a digest.

## Language

### Candidate

**Candidate**:
The person whose job search the system runs. It is the same person who installs and configures it.
_Avoid_: user, job seeker, applicant

**Resume**:
One of the candidate's resumes in one language, with a short description of the roles it is meant for. The system recommends one resume for each vacancy it puts in a digest.
_Avoid_: CV, resume template, track

**Candidate profile**:
A hand-edited description of the candidate: stack, level, geography, time zones, salary floor, unwanted domains. Hard conditions and rejection reasons are taken from it.
_Avoid_: profile (on its own), settings, questionnaire

**Hard condition**:
An unambiguous rule from the candidate profile that drops a vacancy before any model sees it, for example a vacancy age, a salary below the floor, or a stop word in the title.
_Avoid_: filter, criterion

**Rejection reason**:
One of the candidate's own named reasons, set up during onboarding and kept in the candidate profile, for which triage drops a vacancy, for example "requires relocation". A catch-all `other` always exists.
_Avoid_: triage reason, filter reason

### Search

**Vacancy**:
One position at one employer, found in some source.
_Avoid_: job, posting, position, opening

**Source**:
A place vacancies come from: an ATS board, a listing page, an aggregator or a Telegram channel. The candidate picks their own sources. Nothing is preselected except a few global aggregators.
_Avoid_: provider, feed, board (when any kind of source is meant)

**Listing page**:
A web page that lists vacancies and is not an ATS board the system has an adapter for, for example a company's own career page on a custom ATS, or an aggregator's search results.
_Avoid_: web source, career site, custom ATS

**Original vacancy**:
The page of a vacancy at the employer itself or on its ATS board, linked from another source such as a Telegram post. A vacancy's full text and identity come from its original vacancy. When it can't be read, they come from what the linking source gave.
_Avoid_: original, apply link, primary source

**Duplicate**:
A vacancy already met in this or another source: same company, same title, same role content. The same title in different teams of one company is not a duplicate.
_Avoid_: copy, repeat

**Possible duplicate**:
An earlier vacancy of the same company with a similar title, listed by some source in the last 60 days. Code finds it, and triage decides whether the new vacancy is its duplicate. A vacancy dropped by a hard condition is never one.
_Avoid_: original, candidate

**Seen vacancy**:
A vacancy that has already been evaluated, with any outcome, including being dropped. It does not appear in a digest again. There are three exceptions. A duplicate stops being seen when a hard condition drops the vacancy it duplicates. Another: a source lists a vacancy that was dropped or found to be a duplicate again, and its decision fields have changed (title, company, location, remote, salary, or a publication date moved forward). It then stops being seen and goes to triage again. The third: the candidate asks for a rescore.
_Avoid_: processed, old

### Evaluation

**Triage**:
The first model pass. It decides whether a vacancy is worth scoring at all, and when it drops one it names a rejection reason.
_Avoid_: screening, pre-filter

**Score**:
A 0–100 rating of how well a vacancy that passed triage fits the candidate, with the recommended resume and a short rationale.
_Avoid_: rating, match, grade

**Rescore**:
Another chance for recently found vacancies that a hard condition or triage dropped, asked for by the candidate after changing the candidate profile. Those that pass the current hard conditions, and all that triage dropped, go to triage again in the next run.
_Avoid_: retry, re-evaluation

### Result

**Run**:
One pass of the whole pipeline, scheduled or manual, from collecting vacancies to sending the digest.
_Avoid_: job, execution, iteration

**Digest**:
One Telegram message per run with the vacancies that fit, each with its score, recommended resume and short rationale. It is also archived as Markdown. Warnings about failed sources and runs unlike the ones before are gathered in a service block at the end.
_Avoid_: report, newsletter, notification
