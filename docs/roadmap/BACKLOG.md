# Backlog

Implementation-ready tasks for the [roadmap](ROADMAP.md). Each task is one pull request. Priority: **P0** fixes a critical or high audit finding, **P1** is needed for its milestone, **P2** can slip.

Effort: XS under 2 hours, S up to a day, M 2 to 4 days, L 1 to 2 weeks. Finding ids (A1 and so on) are in the [audit](REPOSITORY_AUDIT.md); each has a repro test in [`tests/test_repro_audit.py`](../../tests/test_repro_audit.py) whose assertion the fix must flip.

## First ten, in order

| # | Task | Why this position |
|---|---|---|
| 1 | SP-01 CI matrix | Every later change needs it, Windows especially for the lock |
| 2 | SP-08 Live evidence per item | Closes a duplicate path (A12b) in a few lines, no storage change |
| 3 | SP-09 Never reissue an uploaded item | Closes a duplicate path (A6) in a few lines |
| 4 | SP-04 `unblock` names its block | A restriction can be lifted by accident today (A14) |
| 5 | SP-06 Safe append and torn-tail report | Prerequisite for the lock's crash story (A2) |
| 6 | SP-15 Schema field on log entries | Must land before any new entry kind, for the 0.1.0 copy |
| 7 | SP-11 Lock | Fixes the race (A1) |
| 8 | SP-12 Atomic reservation | Builds on the lock; carries the fingerprint later |
| 9 | SP-10 Ledger home and login identity | Fixes cross-manifest budgets (A3) |
| 10 | SP-13 Migration of version 1 logs | Needed before the live channel can upgrade |

Then SP-21 (fail-closed errors) and SP-20 (lifecycle).

## M0. Hygiene

### SP-01. CI on three operating systems
- **Priority** P0. **Effort** XS. **Depends on** nothing.
- **Description.** `.github/workflows/test.yml` runs `python -m unittest` on Python 3.10 and 3.13 for `ubuntu-latest`, `macos-latest`, `windows-latest`, on `pull_request` only. No schedule, no cache, no artifacts.
- **Acceptance.** Workflow green on a pull request; README compatibility table lists exactly what CI runs.
- **Tests.** The existing suite. If Windows fails on `zoneinfo` (H1), record it and decide on `tzdata` separately.

### SP-02. Skip the live ffprobe test on a broken FFmpeg
- **Priority** P2. **Effort** XS. **Depends on** nothing.
- **Description.** `tests/test_ffprobe_live.py` skips unless `ffmpeg -version` and `ffprobe -version` both exit 0 (A17).
- **Acceptance.** Suite passes on a machine whose FFmpeg cannot load its libraries.
- **Tests.** The test's own skip condition, exercised with a fake `PATH` entry that exits 1.

### SP-03. Validate log entry shape
- **Priority** P1. **Effort** XS. **Depends on** nothing.
- **Description.** `read_log` requires `ts` (parseable) and `cmd` on every entry and reports the line number (A10).
- **Acceptance.** A line without `ts` exits 2 with "line N".
- **Tests.** Flip `test_A10_log_entry_without_ts_is_a_traceback`.

### SP-04. `unblock` names the block it lifts
- **Priority** P0. **Effort** XS. **Depends on** nothing.
- **Description.** With more than one active block, `unblock` without `--kind` refuses and lists them. A `restriction` is only lifted by `--kind restriction` (A14).
- **Acceptance.** Restriction plus caption mismatch, `unblock --reason x` refuses; `--kind caption-mismatch` leaves the restriction.
- **Tests.** Flip `test_A14_unblock_without_kind_also_lifts_a_restriction`.

### SP-05. Reject nonexistent local times
- **Priority** P2. **Effort** XS. **Depends on** nothing.
- **Description.** `validate` reports a local time that does not exist in the manifest's zone and asks for an offset on a repeated one (A13).
- **Acceptance.** `2027-03-28T02:30` in `Europe/Paris` is an error; `2027-10-31T02:30` is an error without an offset.
- **Tests.** Flip `test_A13_validate_accepts_a_nonexistent_local_time`; add the October case.

### SP-06. Safe append and torn-tail report
- **Priority** P0. **Effort** S. **Depends on** SP-03.
- **Description.** `append` writes a newline first if the file does not end with one. `read_log` returns a torn final line separately; read-only commands print a warning and continue; state-changing commands refuse and point to `doctor` (A2).
- **Acceptance.** `status` works with a torn tail and says so; `next --apply` refuses.
- **Tests.** Flip both A2 repro tests.

### SP-07. Make the docs match the code
- **Priority** P1. **Effort** XS. **Depends on** nothing.
- **Description.** Add `temporarily-blocked` to the default `restriction_codes` and tell the agent in `SKILL.md` to pass `--error-code temporarily-blocked` when the UI shows a block message without a code, until SP-21 classifies messages. Add `SECURITY.md` (reporting, what the CLI never does). README compatibility table.
- **Acceptance.** No sentence in `SKILL.md` promises a behaviour without a test.
- **Tests.** `record --result error --error-code temporarily-blocked` sets a restriction block.

### SP-08. Live evidence per item
- **Priority** P0. **Effort** S. **Depends on** nothing.
- **Description.** Replay keeps, per item, the latest audit evidence from a reading of that item's platform and account, instead of only the last audit's list (A12b).
- **Acceptance.** A YouTube-only audit does not change the live status of Instagram items.
- **Tests.** Flip `test_A12_a_narrower_audit_drops_live_items_and_next_reissues_them`.

### SP-09. Never reissue an uploaded item
- **Priority** P0. **Effort** XS. **Depends on** nothing.
- **Description.** `next` skips any item with a `record --result uploaded`, matched or not. A mismatched upload is resolved by `caption-fixed` or an owner-approved deletion (A6).
- **Acceptance.** After `uploaded` with a mismatch and `unblock`, `next` gives a different item.
- **Tests.** Flip `test_A6_unblocking_a_caption_mismatch_reissues_an_uploaded_item`.

## M1. One writer, one budget

### SP-10. Ledger home and login identity
- **Priority** P0. **Effort** M. **Depends on** SP-15.
- **Description.** `$SOCIAL_PLANNER_HOME` (defaults per OS, mode `0700`). Manifest `accounts` map with `platform`, `handle`, `login`. Meta uploads, errors and blocks go to `ledgers/<login>.jsonl`; pacing reads from it (A3).
- **Acceptance.** Two manifests declaring one login share one 24 h count; different logins do not.
- **Tests.** Flip `test_A3_a_second_manifest_folder_gets_a_fresh_meta_budget`; add a two-login test.

### SP-11. Lock
- **Priority** P0. **Effort** S. **Depends on** SP-06.
- **Description.** `store/lock.py`: `O_CREAT | O_EXCL` lock file with pid, host, command, start time; held from first read to last append in every writing command; waits up to 10 s, then refuses naming the holder.
- **Acceptance.** Two processes running `next --apply` together: exactly one succeeds.
- **Tests.** Multi-process test with `multiprocessing`; stale-lock test (dead pid) reports and does not break.

### SP-12. Atomic reservation
- **Priority** P0. **Effort** S. **Depends on** SP-11.
- **Description.** `next --apply` writes `reserve` with `op` id and a 30-minute lease. `record` requires the `op`. Reservations are per login, so YouTube and Meta can be reserved at once.
- **Acceptance.** Repro A1 flips: the second agent is refused.
- **Tests.** Flip both A1 repro tests; lease expiry test.

### SP-13. Migration of version 1 logs
- **Priority** P0. **Effort** S. **Depends on** SP-10.
- **Description.** `doctor --migrate` imports upload, error and block entries from `planner-log.jsonl` into the login ledger, tagged `migrated_from`, idempotently. The source file is not changed.
- **Acceptance.** `status` before and after migration shows the same 24 h count and blocks.
- **Tests.** Round trip on `examples/planner-log.sample.jsonl`; running twice imports nothing new.

### SP-14. `doctor`
- **Priority** P1. **Effort** S. **Depends on** SP-06, SP-11.
- **Description.** Read-only report: home, ledgers, lock holder, torn tails, schema versions, logs without a ledger, FFmpeg health. `--repair` moves torn fragments to `quarantine/` after printing them. `--break-lock --reason` for a stale lock.
- **Acceptance.** Each condition has a line and an exit code.
- **Tests.** One per condition.

### SP-15. Schema field on log entries
- **Priority** P0. **Effort** XS. **Depends on** nothing.
- **Description.** Every new entry carries `schema: 2`. Writes refuse when the newest entry has a higher schema. Entry kinds marked `safety` that the reader does not know stop decisions.
- **Acceptance.** A log with `schema: 3` refuses writes with an upgrade message.
- **Tests.** Unit tests in `test_log.py`; H2 check: a 0.1.0 replay of a schema 2 log in a test.

## M2. Honest states

### SP-20. Lifecycle states
- **Priority** P0. **Effort** M. **Depends on** SP-12.
- **Description.** `lifecycle.py` with the states and transitions in [the architecture](TARGET_ARCHITECTURE.md#lifecycle). Replay computes one state per item.
- **Acceptance.** `status --json` lists items per state. Nothing at `unknown` or later is issued.
- **Tests.** One per transition; flip A5, A8, A9.

### SP-21. Error classes, fail closed
- **Priority** P0. **Effort** S. **Depends on** SP-10.
- **Description.** `errors.json` with codes and message patterns per platform and provider, each with a source. `record --result error --class --outcome`; unmatched errors are `unknown` and block the login.
- **Acceptance.** "You're temporarily blocked" without a code blocks Meta; `fb-link-limit` is `composer-refused` and takes no slot.
- **Tests.** Flip A4 and A15.

### SP-22. Content fingerprints
- **Priority** P0. **Effort** S. **Depends on** SP-12.
- **Description.** sha256 over platform, account, kind, caption, title, render hash and schedule. Stored at `reserve` and `record`. `record` compares the readback with the reserved snapshot; an edited item after `submitted_ok` shows as `changed`.
- **Acceptance.** Both A7 repro tests flip.
- **Tests.** Flip A7; render file changed between `next` and `record` refuses.

### SP-23. Evidence store
- **Priority** P1. **Effort** S. **Depends on** SP-08, SP-20.
- **Description.** Generalise SP-08: each applied reading writes per-item observations (status, slot, caption verdict, id, `read_at`). Lifecycle transitions read from them.
- **Acceptance.** An item seen `failed` after `submitted_ok` becomes `failed`.
- **Tests.** Transition tests from readings.

### SP-24. `reconcile`
- **Priority** P0. **Effort** M. **Depends on** SP-20, SP-23, SP-25.
- **Description.** Settles `reserved`, `unknown` and `submitted` items from fresh, complete readings; never retries; writes the evidence used.
- **Acceptance.** Found and matching becomes `submitted_ok`; absent from a complete reading 15 minutes after reservation becomes `absent`; anything else stays.
- **Tests.** One per outcome, plus stale and incomplete readings.

### SP-25. Reading freshness and account handle
- **Priority** P1. **Effort** S. **Depends on** nothing.
- **Description.** `read_at` required with `--apply`; age limits per decision type; `account_handle`, `complete`, `rows_seen` fields; handle compared with the manifest.
- **Acceptance.** A two-month-old reading is refused for `reconcile` and flagged in `audit`.
- **Tests.** Flip `test_A12_a_two_month_old_reading_audits_without_a_warning`; wrong handle refused.

### SP-26. Platform id format and audit check
- **Priority** P1. **Effort** S. **Depends on** SP-23.
- **Description.** Per-platform id patterns; `record` refuses a non-matching id. `audit` reports a recorded id absent from a complete covering reading and offers the observed one.
- **Acceptance.** `thumbnail_7781` is refused for Instagram. A wrong numeric id (the field case: a number from an image file name) passes the format check and is reported by the audit.
- **Tests.** Flip `test_A11_a_recorded_id_that_no_reading_shows_is_not_reported`.

### SP-27. `retry` with the owner's reason
- **Priority** P1. **Effort** XS. **Depends on** SP-24.
- **Description.** Moves an `absent` item back to `approved`; logs the reason. Refuses any other state.
- **Acceptance.** `retry` on `unknown` refuses and points to `reconcile`.

### SP-28. `status` and `report`
- **Priority** P1. **Effort** S. **Depends on** SP-20.
- **Description.** Counts per state, blocks per login, next allowed time per login, items needing attention with the command that resolves each.
- **Acceptance.** Every refusal message names a command.

## M3. Volume rules

### SP-30. Implement the volume plan
- **Priority** P1. **Effort** M. **Depends on** SP-10, SP-21.
- **Description.** Tasks 1 to 5 of `docs/superpowers/plans/2026-12-19-volume-rules.md` (uncommitted in the `feat/volume-ramp` worktree), with counts read from the login ledger.
- **Acceptance.** The plan's own acceptance tests.

### SP-31. Ramp resets only on signal errors
- **Priority** P0 within M3. **Effort** XS. **Depends on** SP-21, SP-30.
- **Description.** Amend the volume rule "any Meta error resets the baseline": `restriction`, `content-rejected` and `unknown` reset; `composer-refused`, `auth`, `transient` do not. Needs the owner's yes, since it changes an approved spec.
- **Tests.** A link-limit refusal on day 10 leaves the day-12 cap at 12.

## M4. Platform requirements registry

### SP-40. Registry format and loader
- **Priority** P1. **Effort** S. **Description.** `requirements/*.json` per [PLATFORM_REQUIREMENTS.md](PLATFORM_REQUIREMENTS.md); loader validates fields and labels. **Tests.** Schema tests; stale `verified` warning.

### SP-41. First entries
- **Priority** P1. **Effort** S. **Depends on** SP-40. **Description.** Entries from the tables in PLATFORM_REQUIREMENTS.md; `model.py` defaults read from the registry. **Acceptance.** Defaults unchanged in behaviour.

### SP-42. Deterministic media checks
- **Priority** P1. **Effort** M. **Depends on** SP-40. **Description.** Codec, container, resolution, aspect, frame rate, audio presence, silence, black frames, decode errors, via `ffprobe` and `ffmpeg` filters; `unchecked` when FFmpeg is missing. **Tests.** Generated clips (when FFmpeg works) and fake probe results.

### SP-43. Text limits
- **Priority** P1. **Effort** S. **Description.** Caption, title, description, hashtag and mention limits, X weighted counting. **Tests.** Boundary cases per platform.

### SP-44. Link quota per account
- **Priority** P1. **Effort** S. **Depends on** SP-10. **Description.** `rules.link_quota` per account and calendar month, counted in the ledger; `next` refuses a linked item past the quota. **Tests.** Ninth link post in a month refused.

### SP-45. Generated requirements table
- **Priority** P2. **Effort** XS. **Description.** `planner requirements --markdown`. **Tests.** Snapshot of the output.

## M5. Plan, diff, approve

### SP-50. `plan`
- **Priority** P1. **Effort** S. **Depends on** SP-20. **Description.** Ordered items, sessions and caps that apply; no writes. **Tests.** Same inputs give the same plan.

### SP-51. `diff`
- **Priority** P1. **Effort** S. **Depends on** SP-23. **Description.** Plan against readings: create, live, changed, unplanned, failed. **Tests.** One per category.

### SP-52. `approve` and the approval check
- **Priority** P0 within M5. **Effort** S. **Depends on** SP-22, SP-50. **Description.** Plan hash with `--by`; `next` refuses fingerprints outside an approved plan; optional `approval.txt` mode. **Tests.** Edited caption refused; removed item allowed.

### SP-53. `pause` and `resume`
- **Priority** P1. **Effort** XS. **Depends on** SP-10. **Description.** Writes to every ledger in the home. **Tests.** `next` refused in two manifests.

### SP-54. `expires`
- **Priority** P1. **Effort** XS. **Description.** Item field; `next` refuses after it; `plan` lists it. **Tests.** Boundary at the minute.

### SP-55. Command effect labels
- **Priority** P2. **Effort** XS. **Description.** Each command declares `read`, `write` or `destructive` in `--help` and `--json`. **Tests.** Every command has a label.

## M6. Providers

### SP-60. Descriptors and the operation handshake
- **Priority** P1. **Effort** M. **Depends on** SP-52. **Description.** `providers/*.json`, `next --provider`, operation payload, `record --evidence`. **Tests.** Descriptor schema; refusal for a missing capability.

### SP-61. Buffer MCP
- **Priority** P2. **Effort** S. **Depends on** SP-60. **Description.** Descriptor, error table, evidence parser for `create_post` and `list_posts`. **Tests.** Fixtures from Buffer's docs, one per status.

### SP-62. Postiz
- **Priority** P1. **Effort** S. **Depends on** SP-60. **Description.** Same for Postiz MCP or API; `releaseId: "missing"` maps to `unknown`. **Tests.** Fixtures from Postiz docs.

### SP-63. Metricool, read-only
- **Priority** P2. **Effort** S. **Description.** Status and metrics evidence only. **Tests.** Fixtures.

### SP-64. Manual provider
- **Priority** P1. **Effort** XS. **Description.** Owner uploads by hand; `record-external` with time when known. **Tests.** Hand upload settles an item without a pacing count guess.

### SP-65. Adapter guide
- **Priority** P2. **Effort** XS. **Description.** CONTRIBUTING section from [the outline](PROVIDER_INTEGRATIONS.md#adapter-contribution-guide-proposed-outline).

## M7. Analytics

### SP-70. Metrics store
- **Priority** P1. **Effort** S. **Description.** `metrics.jsonl` per [the spec](ANALYTICS_SPEC.md#data-model); `metrics add`. **Tests.** Required fields; `null` values with reason.

### SP-71. CSV import maps
- **Priority** P1. **Effort** S. **Description.** YouTube Studio and Business Suite exports; column maps as data. **Tests.** Fixtures built by hand from column headers, no real data.

### SP-72. Equal-age report
- **Priority** P1. **Effort** S. **Description.** 24 h, 7 d, 30 d windows at ±10 %; per platform; missing cells counted. **Tests.** Window edges; cross-platform refusal.

### SP-73. Experiments
- **Priority** P2. **Effort** S. **Description.** Hypothesis recorded first; small-sample wording fixed. **Tests.** Refuse when items already have metrics.

### SP-74. UTM and store campaign links
- **Priority** P2. **Effort** S. **Description.** `validate --fix-links` writes tagged caption files after showing the diff. **Tests.** Existing parameters kept.

## M8. Calendar and content

### SP-80. Brand profile checks
- **Priority** P2. **Effort** S. **Description.** `brand.json` warnings. **Tests.** One per check.

### SP-81. Calendar placement
- **Priority** P2. **Effort** M. **Description.** Deterministic greedy placement with explained conflicts, output as a manifest diff. **Tests.** Same inputs, same output; every unplaced item has a reason.

### SP-82. `inventory scan`
- **Priority** P2. **Effort** S. **Description.** Globs from `brand.json`; assets not in any manifest. **Tests.** Temporary directory fixtures.

### SP-83. CSV and `.ics` export
- **Priority** P2. **Effort** S. **Tests.** Round trip of CSV; `.ics` validates against RFC 5545 basics.

### SP-84. Static HTML calendar and weekly report
- **Priority** P2. **Effort** S. **Description.** One self-contained HTML file, no scripts from the network. **Tests.** Snapshot of the generated file.
