# Roadmap

The order in which social-planner should change, why that order, and what "done" means for each step. Proposed for the owner's approval; no milestone is scheduled and no version is promised until the owner says so.

**The critical path in one line.** Make the gate correct for more than one writer (lock, login ledger), then make its states honest (lifecycle, fail-closed errors, fingerprints), and only then add volume, providers and analytics on top.

## Where the project is

| Version | Date | What it added |
|---|---|---|
| [0.1.0](https://github.com/hamzahamidi/social-planner-skill/releases/tag/v0.1.0) | 13 Dec 2026 | Manifest, log, gate, audit, drafts, stories, CLI, skill |
| [0.1.1](https://github.com/hamzahamidi/social-planner-skill/releases/tag/v0.1.1) | 14 Dec 2026 | Plugin icon, public repository links |
| [0.2.0](https://github.com/hamzahamidi/social-planner-skill/releases/tag/v0.2.0) | 14 Dec 2026 | `next --item` |
| [0.3.0](https://github.com/hamzahamidi/social-planner-skill/releases/tag/v0.3.0) | 16 Dec 2026 | Topic variety rules, `mix` |

In flight, not to be redone:

- [PR #3](https://github.com/hamzahamidi/social-planner-skill/pull/3) (`docs/story-field-reports`): Story link and read-back field reports in `docs/platform-notes.md`. This roadmap does not touch that file.
- `feat/volume-ramp`: approved design and plan (uncommitted files in that worktree: `docs/superpowers/specs/2026-12-19-volume-rules-design.md` and `docs/superpowers/plans/2026-12-19-volume-rules.md`) for a ramped Meta cap, per-platform caps, quiet hours and a `weekly` command. Not implemented. This roadmap sequences it after M2 and amends one rule (see [M3](#m3-volume-rules)).

The live France debt channel runs the installed plugin copy 0.1.0. Every migration step below assumes that copy is upgraded deliberately, never silently.

## Prioritisation model

Each candidate is scored 1 to 5 on six axes. Benefit axes are weighted by what the project exists for: keeping an owner's accounts safe while an agent works.

`score = 3 × impact + 3 × risk reduction + 2 × differentiation − effort − maintenance − (external dependency + technical risk)`

| Candidate | Impact | Risk red. | Differ. | Effort | Maint. | Ext. dep + tech risk | Score |
|---|---|---|---|---|---|---|---|
| Lock and reservation (A1) | 5 | 5 | 3 | 2 | 1 | 2 | 31 |
| Login ledger (A3) | 5 | 5 | 3 | 3 | 2 | 2 | 29 |
| Lifecycle, unknown outcome (A5, A6, A8, A9) | 5 | 5 | 4 | 3 | 2 | 1 | 32 |
| Fail-closed error classes (A4, A14, A15) | 4 | 5 | 3 | 2 | 2 | 1 | 28 |
| Fingerprints, evidence per item (A7, A12b) | 4 | 5 | 4 | 2 | 1 | 1 | 31 |
| CI and small fixes (A2, A10, A13, A16, A17) | 3 | 3 | 1 | 1 | 1 | 0 | 18 |
| Volume ramp and `weekly` | 4 | 2 | 2 | 3 | 2 | 1 | 16 |
| Plan, diff, approve, pause, expiry | 4 | 4 | 4 | 3 | 2 | 1 | 26 |
| Requirements registry and media checks | 3 | 3 | 3 | 3 | 3 | 2 | 16 |
| Buffer MCP provider | 3 | 1 | 3 | 3 | 3 | 3 | 9 |
| Analytics import and equal-age reports | 4 | 0 | 4 | 3 | 2 | 1 | 14 |
| Calendar placement, brand profile, exports | 3 | 1 | 3 | 3 | 2 | 0 | 13 |
| Public MCP server | 2 | 0 | 2 | 3 | 3 | 2 | 2 |

Scores are judgment, written down so they can be argued with. The order below follows them, except where a dependency forces otherwise.

## Milestones

Effort: XS under 2 hours, S up to a day, M 2 to 4 days, L 1 to 2 weeks, for one maintainer working with an agent. Task ids refer to [BACKLOG.md](BACKLOG.md).

```mermaid
flowchart LR
  M0[M0 hygiene] --> M1[M1 one writer, one budget]
  M1 --> M2[M2 honest states]
  M2 --> M3[M3 volume rules]
  M2 --> M4[M4 requirements registry]
  M2 --> M5[M5 plan, diff, approve]
  M5 --> M6[M6 providers]
  M2 --> M7[M7 analytics]
  M5 --> M8[M8 calendar and content]
  M3 & M4 & M5 --> R1[1.0]
```

### M0. Hygiene

- **Objective.** Every pull request runs the tests; small confirmed defects are gone; the docs say what the code does.
- **Problem.** No CI (A16). A broken FFmpeg errors the suite (A17). A log line without `ts` is a traceback (A10). `unblock` without `--kind` lifts a restriction (A14). Nonexistent local times pass (A13). A missing final newline corrupts the next entry (A2, second half). `SKILL.md` promises a block for any "temporarily blocked" that the code does not set (A4, docs half). Two duplicate paths can be closed without new storage: a narrower audit forgets live posts (A12b), and an uploaded item comes back after `unblock` (A6).
- **Scope.** SP-01 to SP-09. SP-08 and SP-09 are patch fixes that M2 later folds into the lifecycle.
- **Non-goals.** Any storage or lifecycle change.
- **Architecture changes.** None.
- **Acceptance.** CI green on Python 3.10 and 3.13 for Linux, macOS and Windows; the matching repro tests in `tests/test_repro_audit.py` changed to assert the fixed behaviour.
- **Migration.** None. Behaviour change: `unblock` with several active blocks now needs `--kind`.
- **Effort.** S in total.
- **Risks.** Windows CI may reveal H1 (`tzdata`). That is the point of running it.
- **Release.** Patch release.

### M1. One writer, one budget

- **Objective.** Two agents, or two manifests for one Meta login, can never get more than the rules allow.
- **Problem.** A1 and A3, both critical.
- **Scope.** Ledger home and login identity (SP-10), lock (SP-11), atomic reservation with operation id and lease (SP-12), migration of version 1 logs (SP-13), `doctor` read-only plus `--repair` for torn tails (SP-14), schema field on entries (SP-15).
- **Non-goals.** New lifecycle states beyond `reserved`; providers.
- **Architecture changes.** [Storage](TARGET_ARCHITECTURE.md#storage): `$SOCIAL_PLANNER_HOME`, `ledgers/<login>.jsonl`, `lock`.
- **Dependencies.** M0 (CI on Windows, for the lock).
- **Acceptance.** Two processes racing `next --apply` give exactly one reservation. Two manifests declaring one login share one 24 h count. An imported 0.3.0 log gives the same `status` counts before and after.
- **Regression tests.** Multi-process race test; cross-manifest cap test; migration round trip on `examples/planner-log.sample.jsonl` and a copy of a real log with captions replaced.
- **Migration.** `doctor --migrate` copies upload and block entries from each `planner-log.jsonl` into the login ledger, keeps the original untouched, and writes a `migrated` marker. A manifest without `login` on its accounts gets `meta-default` and a warning.
- **Effort.** M.
- **Risks.** The live channel on 0.1.0 keeps writing to the old log. The release notes must say to upgrade the installed copy and run `doctor --migrate` once, between sessions.
- **Release.** Minor release.
- **Metrics.** Duplicate issues in the race test: 0. Cross-manifest overshoot: 0.

### M2. Honest states

- **Objective.** The planner never treats "I don't know" as "nothing happened", and never treats "uploaded once" as "published and still there".
- **Problem.** A4, A5, A7, A8, A9, A11, A12a, A15, and the general form of A6 and A12b.
- **Scope.** Lifecycle states (SP-20), error classes with `unknown` as default (SP-21), content fingerprints at `next` and `record` (SP-22), evidence kept per item and platform (SP-23), `reconcile` (SP-24), reading freshness and `account_handle` (SP-25), platform id format and audit check (SP-26), `retry` with owner reason (SP-27), `status` and `report` showing every state (SP-28).
- **Non-goals.** Approval hashes (M5).
- **Architecture changes.** [Lifecycle](TARGET_ARCHITECTURE.md#lifecycle); [errors fail closed](SECURITY_AND_RELIABILITY.md#errors-fail-closed).
- **Dependencies.** M1 (reservations carry the fingerprint).
- **Acceptance.** Every repro test for A4 to A9, A11, A12 asserts the fixed behaviour. An uncoded error blocks the login. A narrower audit never makes `next` reissue a live item.
- **Migration.** Replay maps old entries: `record uploaded matched` to `submitted_ok`, `record uploaded` unmatched to `caption_mismatch`, `record error` with a restriction code to `restriction`, other `record error` to `transient` (old errors keep today's behaviour, new ones default to `unknown`).
- **Effort.** M to L.
- **Risks.** More refusals at first. Each refusal message must name the command that resolves it.
- **Release.** Minor release.
- **Metrics.** Wrongly verified rate (items `submitted_ok` that a later reading shows failed or absent and that `status` still counts as done): 0.

### M3. Volume rules

- **Objective.** Ship the approved `feat/volume-ramp` design on top of the ledger.
- **Problem.** The owner needs about 43 Meta uploads a week for the Weekly plan; the planner allows 10 a day.
- **Scope.** The existing plan's tasks 1 to 5 (SP-30), plus one amendment (SP-31): only `restriction`, `content-rejected` and `unknown` errors reset the ramp baseline. A composer refusal such as the Facebook link limit (A15) does not.
- **Non-goals.** Anything the volume spec lists as a non-goal.
- **Dependencies.** M1 (counts per login), M2 (error classes).
- **Acceptance.** The volume plan's own tests, plus a test that a `composer-refused` record leaves the ramp unchanged.
- **Migration.** New `rules` keys with defaults; old manifests behave as today until the ramp's clean days accumulate.
- **Effort.** M (the plan is written).
- **Risks.** Raising volume is the riskiest change for the live account. Ship it only after M2 has run on the live channel for at least one clean week.
- **Release.** Minor release.
- **Metrics.** Restriction incidents per 1,000 Meta uploads; baseline 1 in the field before the planner existed, none recorded since 13 December 2026.

### M4. Platform requirements registry

- **Objective.** Every platform limit the planner checks has a source, a date and a label saying how sure it is.
- **Scope.** Registry format and loader (SP-40), initial entries from [PLATFORM_REQUIREMENTS.md](PLATFORM_REQUIREMENTS.md) (SP-41), deterministic media checks in `validate` (SP-42), caption, title and hashtag limits (SP-43), `link_quota` per account (SP-44), generated docs table (SP-45).
- **Non-goals.** AI-judgment checks beyond notes.
- **Dependencies.** M2 for `link_quota` counting in the ledger; the rest only needs M0.
- **Acceptance.** `validate` reports a 2,300-character Instagram caption, a 4-minute Short, a video without audio, and a black first second, each citing the registry entry.
- **Effort.** M.
- **Risks.** Registry rot. Each entry carries `verified` and `validate` warns when an entry is older than 180 days.
- **Release.** Minor release.

### M5. Plan, diff, approve

- **Objective.** Nothing is uploaded that the owner did not see as a diff and approve as a hash.
- **Scope.** `plan` (SP-50), `diff` (SP-51), `approve` and the check in `next` (SP-52), `pause` and `resume` (SP-53), `expires` (SP-54), read, write and destructive labels in `--help` and JSON (SP-55).
- **Dependencies.** M2 (fingerprints).
- **Acceptance.** Editing an approved item's caption makes `next` refuse with "changed since approval". `pause` stops `next` for every manifest in the home.
- **Migration.** `rules.approval: "none"` keeps today's behaviour for existing manifests for one minor release, with a warning; the default becomes `"hash"` in the release after.
- **Effort.** M.
- **Release.** Minor release.

### M6. Providers

- **Objective.** The same gate works when Buffer, Postiz or an official API does the posting.
- **Scope.** Provider descriptors and the operation handshake (SP-60), Postiz first (SP-62), then the Buffer MCP descriptor, error table and evidence parser (SP-61), Metricool as read-only provider (SP-63), manual provider for owner uploads (SP-64), adapter guide (SP-65).
- **Non-goals.** The CLI calling any provider itself; official API extension (later, separate).
- **Dependencies.** M5.
- **Acceptance.** A Postiz post list saved as evidence settles an item at `scheduled_seen`; a Postiz create that returns 5xx maps to `unknown`; a restriction on a login refuses a Postiz operation. The same three hold for Buffer.
- **Effort.** M per provider after the first.
- **Risks.** Vendor docs change. Fixtures are copied from docs with a date, and a failing parser is a clear error, never a silent pass.
- **Release.** Minor release per provider.

### M7. Analytics

- **Objective.** The owner can answer "which variants did better at the same age" from local files.
- **Scope.** [ANALYTICS_SPEC.md](ANALYTICS_SPEC.md): `metrics.jsonl` (SP-70), CSV import maps for YouTube Studio and Meta Business Suite (SP-71), equal-age report (SP-72), experiments (SP-73), UTM and store campaign links (SP-74).
- **Dependencies.** M2 (published times from the lifecycle).
- **Effort.** M.
- **Release.** Minor release.
- **Metrics.** Analytics accuracy: imported values match the source export for a sampled 20 rows.

### M8. Calendar and content

- **Scope.** Brand profile checks (SP-80), calendar placement with explained conflicts (SP-81), `inventory scan` (SP-82), CSV and `.ics` export (SP-83), static HTML calendar and weekly report (SP-84).
- **Dependencies.** M5.
- **Effort.** M to L.

### 1.0

1.0 means the public compatibility contract is stable: manifest version 2, log schema 2, CLI command names and exit codes, JSON output keys, provider descriptor format. Criteria: M0 to M5 released; the live channel ran one full month on the new storage with no duplicate and no restriction; migration guide tested on a copy of the live log; CI on three operating systems.

## Minimal and extended roadmaps

| | Minimal (solo maintainer, safety only) | Extended |
|---|---|---|
| Milestones | M0, M1, M2, M3 | M0 to M8, then 1.0 |
| Outcome | Safe for several agents and manifests; volume ramp | Plan as code, providers, analytics, calendar |
| Effort | about 2 to 3 weeks | about 8 to 12 weeks |
| What is given up | Providers, analytics | |

If time is short, stop after M2. M2 alone fixes every critical and high finding.

## Adoption and distribution

Only things that make the tool more useful or easier to trust. No star campaigns, no cross-posting the repository to forums.

| Item | State today | Proposed | Milestone |
|---|---|---|---|
| README | Good, accurate except A4 | Add "what is enforced in code" list, a 60-second demo with the example manifest | M0 |
| Install | Claude plugin, `~/.agents/skills` copy | Add Codex plugin path from the Codex docs; keep only portable frontmatter in `SKILL.md` | M0 |
| CI | none | `unittest` matrix on 3 OS, one run per pull request, no schedule | M0 |
| Release automation | manual | Tag-triggered workflow that checks `plugin.json` version equals the tag and attaches a zip with SHA256SUMS. The owner builds releases by hand today; the workflow only verifies | M1 |
| Changelog | GitHub releases | `CHANGELOG.md` with a migration section per release | M1 |
| SemVer | followed | Document the compatibility contract above | M1 |
| Security policy | none | `SECURITY.md`: how to report, what the CLI never does (credentials, network) | M0 |
| Issue templates | platform lesson | Add bug report with `doctor` output, provider request | M1 |
| Compatibility list | README | Table of hosts, Python versions and OS actually tested in CI | M0 |
| Adapter docs | none | [Provider guide](PROVIDER_INTEGRATIONS.md#adapter-contribution-guide-proposed-outline) | M6 |
| Examples | one manifest | Add a two-language campaign and a two-manifest shared-login example | M1 |
| Migration docs | none | Per release, tested on a copy of a real log | M1 |

## Success metrics

Baselines first. Where no baseline exists, the first task is to measure it.

| Metric | How measured | Baseline (19 Dec 2026) |
|---|---|---|
| Duplicate rate | Items with two `submitted` entries, or two live posts matching one item, per 100 uploads | None found in the field run; the race and reissue paths exist (A1, A5, A6, A12b) |
| Caption mismatch rate | `caption_mismatch` per 100 uploads | 0 mismatches over 70 matched items in the 14 Dec audit |
| Verification coverage | Items at `submitted_ok` or later divided by items uploaded | Not measured; `status` shows verified of planned |
| Wrongly verified rate | Items counted done that a later reading shows failed or gone | Not measurable today (A9) |
| Wrong id rate | Recorded ids that no covering reading shows | 11 of 12 on 16 Dec 2026 |
| Recovery success | `unknown` items settled by `reconcile` without a duplicate | Not measurable today |
| Missed posts | Items past their time and not `published_seen` | 8 missing reels and 7 missing Stories found by the 14 Dec audit, since scheduled |
| Restriction incidents | Restriction records per 1,000 Meta uploads | 0 since the planner; 1 before |
| Batch time | Minutes from `session start` to `session end` per Meta upload | 11 minutes for 3 uploads on 14 Dec (02:40 to 02:51) |
| Tool calls and tokens per publication | From host transcripts, sampled | Not measured |
| Critical-path test coverage | Lines of `gate.py`, `state.py`, `log.py` covered | Not measured; `coverage` is not a dependency, run it ad hoc |
| Setup time | Minutes from clone to first `validate` on the example | Not measured |
| Share of features without paid providers | Commands that need no account | 100 % |
| Analytics accuracy | Imported values equal to source for a 20-row sample | n/a until M7 |
