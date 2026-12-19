# Repository audit

Audit of [`hamzahamidi/social-planner-skill`](https://github.com/hamzahamidi/social-planner-skill) at [`v0.3.0`](https://github.com/hamzahamidi/social-planner-skill/releases/tag/v0.3.0) (commit `6dc9a0e`), on 19 December 2026. It separates defects reproduced by a test from hypotheses that still need evidence.

**Verdict.** The gate is a good idea built on one wrong assumption: that exactly one agent, one manifest and one process ever touch the log. Every high finding below comes from that assumption. The pacing rules, caption readback and audit matching are sound and worth keeping. The fixes are small in code but change the storage layout, so they belong before any new feature, including the approved volume ramp.

## How the evidence was gathered

- **Code read.** All 18 modules under [`skills/social-planner/social_planner/`](../../skills/social-planner/social_planner), 1,696 lines; `render.py` was read only in part, after checking that it imports nothing but `timeutil`. No module imports a network library. Also read: [`SKILL.md`](../../skills/social-planner/SKILL.md), the [README](../../README.md) and [platform notes](../../docs/platform-notes.md).
- **Tests run.** `python3 -m unittest` on Python 3.10, 3.11.12 and 3.13, each 123 tests, 122 pass. The one error is `test_live_ffprobe`, because the local Homebrew FFmpeg 9.1 build cannot load `libx265.217.dylib`. `ffprobe` is broken on this machine too, so live probing is unverified here.
- **Reproductions added.** [`tests/test_repro_audit.py`](../../tests/test_repro_audit.py) holds 25 tests. Each passes today and pins the current behaviour of one finding. A fix must change the assertion that names it.
- **Field evidence.** The France debt channel run of 13 to 16 December 2026, from the session hand-over notes. It is one Page, one Instagram account and one operator, so it shows what can happen, not how often.

## Findings at a glance

| Id | Severity | Finding | Status | Fix task |
|---|---|---|---|---|
| A1 | Critical | Two agents get the same item from `next` and both upload it | Confirmed | SP-11, SP-12 |
| A3 | Critical | A second manifest folder gets a fresh Meta budget for the same login | Confirmed | SP-10, SP-13 |
| A12b | High | A narrower `audit --apply` forgets live posts, so `next` issues them again | Confirmed | SP-08, SP-23 |
| A4 | High | A Meta error without a listed code never blocks | Confirmed, contradicts `SKILL.md` | SP-07, SP-21 |
| A5 | High | An `error` record reissues the same item with no reconcile step | Confirmed | SP-20 |
| A6 | High | `unblock` of a caption mismatch reissues an item that is already on the platform | Confirmed | SP-09 |
| A7 | High | Verification is not bound to content: edits after `next` or after verification go unnoticed | Confirmed | SP-22 |
| A2 | Medium | A torn last line stops every command, `status` included; a missing newline glues entries | Confirmed | SP-06, SP-14 |
| A8 | Medium | A pending item found live by an audit still blocks every upload | Confirmed | SP-24 |
| A9 | Medium | `verified` is permanent, even after the platform shows the post failed or gone | Confirmed | SP-20, SP-23 |
| A11 | Medium | Recorded platform ids are never checked; 11 wrong ids went unnoticed in the field | Confirmed | SP-26 |
| A14 | Medium | `unblock` without `--kind` also lifts a restriction | Confirmed | SP-04 |
| A15 | Medium | An error that uploaded nothing takes a 24 h slot | Confirmed | SP-21, SP-31 |
| A12a | Medium | A reading of any age audits without a warning | Confirmed | SP-25 |
| A13 | Low | A local time that does not exist (DST) passes `validate` | Confirmed | SP-05 |
| A10 | Low | A log line without `ts` crashes with a traceback | Confirmed | SP-03 |
| A16 | Low | No CI: nothing runs the tests on a pull request | Confirmed | SP-01 |
| A17 | Low | `test_live_ffprobe` errors when FFmpeg is installed but broken | Confirmed | SP-02 |
| H1 to H8 | n/a | Hypotheses, listed at the end | Unconfirmed | |

Each finding's fix and regression tests are specified in its [backlog](BACKLOG.md) task. Severity is graded by effect on the owner: **critical** can publish a duplicate or trigger a platform restriction with no human mistake; **high** can do the same after a routine action; **medium** gives a wrong picture or stops work; **low** is a rough edge.

## Architecture as it stands

```mermaid
flowchart LR
  M[manifest.json] --> L[load_manifest]
  O[observed/*.json<br/>written by the agent] --> R[load_reading]
  G[planner-log.jsonl<br/>next to the manifest] --> P[read_log + replay]
  L & R & P --> C{command}
  C -->|validate| V[validate.py + ffprobe]
  C -->|audit, drafts, stories, mix| A[match.py + audit.py]
  C -->|session, next, record, unblock| GA[gate.py]
  GA -->|append| G
  A -->|audit --apply| G
```

- **State is derived.** `replay()` in [`state.py`](../../skills/social-planner/social_planner/state.py) folds the JSONL log into a `State`. Nothing else is stored. This is the right design: no counter to drift, and history explains every decision.
- **Each command reads, decides, then appends.** [`cli.py`](../../skills/social-planner/social_planner/cli.py) `Context.__init__` reads the whole log; the gate decides on that snapshot; `log.append()` writes one line with `fsync`. There is no lock between the read and the write.
- **The log lives next to the manifest.** `log_path()` in [`log.py`](../../skills/social-planner/social_planner/log.py) returns `manifest.parent / "planner-log.jsonl"`. The log is scoped to a folder, while the risk it guards against (a Meta restriction) is scoped to a login.
- **Lifecycle is implicit.** An item has no state field. It is "pending" if the last `next` named it, "verified" if a matching `record` exists, "live ok" if the last audit listed it. Everything else is one undifferentiated "not done".
- **Dependencies.** Standard library only. `ffprobe` is optional (`--no-probe`). This is a real strength and the roadmap keeps it.

## Confirmed defects

### A1. Two agents get the same item and both upload it (critical)

- **Where.** `cli.Context.__init__` reads the log; `gate.next_item` decides; `Context.write` appends. No lock, no re-read, no check that the log is unchanged.
- **Reproduction.** `test_A1_two_agents_both_get_an_item_and_the_first_cannot_record`: two contexts read the log, both run `next --apply`, the log holds `next ig0` twice. `test_A1_a_second_agent_leaves_the_first_upload_unrecordable`: with `--item` the two agents get different items; the first agent's `record` is then refused ("was not issued by next") because `pending` holds only the latest `next`.
- **Expected.** The second `next` refuses because an item is pending.
- **Actual.** Both agents are told to upload `ig0`. With different items, one upload happens on the platform but cannot be recorded, so it counts toward no cap and stays issuable.
- **Impact.** A duplicate post, or an uncounted Meta upload. Two Claude sessions on one channel is not exotic: the hand-over notes warn "The log is shared: do not start a Meta session from the main session meanwhile". That warning is a prose rule doing the job of a lock.
- **Fix.** An exclusive lock file held from the log read to the append, for every state-changing command, with the decision re-made under the lock. See [the storage comparison](TARGET_ARCHITECTURE.md#storage).
- **Regression tests.** Two processes started together with `next --apply`: exactly one succeeds. A lock left by a dead process is detected and reported, never broken silently.
- **Effort.** S (one module, about 60 lines, cross-platform care for Windows).

### A3. A second manifest folder gets a fresh Meta budget (critical)

- **Where.** `log.log_path()`; `cli.main` only refuses a missing log, and `--new-log` is the documented answer for a new manifest.
- **Reproduction.** `test_A3_a_second_manifest_folder_gets_a_fresh_meta_budget`: manifest A reaches its 24 h cap of 1; manifest B in another folder, same Meta account, issues an item at once.
- **Expected.** The 24 h count follows the Meta login, whatever the manifest.
- **Actual.** Each folder keeps its own count. Two manifests allow 20 uploads in 24 h, which is the volume that produced error 1390008 in the field.
- **Impact.** The single safeguard the project exists for is bypassed by organising files sensibly, for example one manifest per campaign. The build hand-over recorded this as a known ruling ("two manifests for one Meta login still keep two budgets"); this audit grades it critical because separate manifests per campaign or month are a natural way to organise files; the live log's manifest name (`manifest-meta-dec.json`) suggests a monthly split, which is an inference, not a confirmed practice.
- **Fix.** An account ledger keyed by a declared account identity (`meta:<business-id or page handle>`), stored outside the manifest folder (default `~/.local/state/social-planner/` or `$SOCIAL_PLANNER_HOME`). Pacing reads every manifest's uploads for that account from it. Locking a per-manifest log does not fix this.
- **Regression tests.** Two manifests that declare the same account share one budget; two different accounts do not.
- **Effort.** M (new storage location, migration of existing logs, docs).

### A12b. A narrower audit forgets live posts (high)

- **Where.** `state.replay` keeps only `last_audit`; `gate.next_item` treats `last_audit["caption_ok_items"]` as done.
- **Reproduction.** `test_A12_a_narrower_audit_drops_live_items_and_next_reissues_them`: an Instagram audit marks four items live, `next` refuses ("nothing left"); a YouTube-only `audit --apply` follows; `next` issues `ig0` again.
- **Expected.** Live evidence is kept per item and per platform until a newer reading of that platform contradicts it.
- **Actual.** The latest audit replaces all evidence, including for platforms it did not read.
- **Impact.** Any item confirmed only by an audit (a post made outside the gate, or a cross-post fixed by hand, which `SKILL.md` tells the agent to settle with `audit --apply`) becomes issuable after an unrelated audit. That is a duplicate post.
- **Fix.** Fold audit evidence into per-item observations keyed by platform and account, each with its reading time.
- **Effort.** S.

### A4. A Meta error without a listed code never blocks (high)

- **Where.** `gate.record`: a block is set only when `entry["code"] in manifest.rules.restriction_codes` (default `["1390008", "368"]`).
- **Reproduction.** `test_A4_an_uncoded_temporarily_blocked_error_sets_no_block`: `--result error --message "You're temporarily blocked"` without a code sets no block; 120 s later `next` issues the next Meta item.
- **Expected.** [`SKILL.md`](../../skills/social-planner/SKILL.md) says a restriction block is set for "error 1390008, 368, or any 'temporarily blocked'". Any Meta error the planner cannot classify as safe should stop Meta uploads.
- **Actual.** The classification is fail-open. It depends on the agent typing a code that matches a list.
- **Impact.** The UI often shows only a sentence. An agent that records the sentence faithfully gets permission to continue. Meta restrictions escalate when retried (field report, December 2026).
- **Fix.** Classify errors into `restriction`, `rate-limit`, `auth`, `content-rejected`, `composer-refused`, `transient`, `unknown`. Default to `unknown`, which blocks the platform family until `reconcile` and an owner decision. Match codes and message patterns from a versioned table. See [error classification](SECURITY_AND_RELIABILITY.md#errors-fail-closed).
- **Effort.** S.

### A5. An error record reissues the same item (high)

- **Where.** `gate.next_item` excludes only `verified` and `live_ok` items.
- **Reproduction.** `test_A5_an_error_record_reissues_the_same_item`.
- **Expected.** An error whose outcome is uncertain (a timeout, a closed tab, a spinner that never ended) leaves the item `unknown`. Only a reconcile against a fresh reading can move it back to `ready`.
- **Actual.** Every error is treated as "nothing happened". The next `next` hands out the same item.
- **Impact.** Duplicate posts after ambiguous failures, the most common failure mode of browser automation.
- **Fix.** Explicit lifecycle states (see [lifecycle](TARGET_ARCHITECTURE.md#lifecycle)). `record --result error` takes `--outcome none|unknown`, default `unknown`.
- **Effort.** S once the lifecycle exists.

### A6. Unblocking a caption mismatch reissues an uploaded item (high)

- **Where.** `state._apply_record` sets `verified` only on a match; `gate.unblock` clears the block; `next_item` sees an unverified item.
- **Reproduction.** `test_A6_unblocking_a_caption_mismatch_reissues_an_uploaded_item`.
- **Expected.** An item recorded as `uploaded` is never issued again, matched or not. Its next step is `caption-fixed`, a recorded owner decision to accept it, or an owner-approved deletion.
- **Actual.** The owner's "go on" makes the planner ask for the same upload again.
- **Fix.** Lifecycle state `submitted` with a caption verdict, separate from `verified`.
- **Effort.** S.

### A7. Verification is not bound to content (high)

- **Where.** `gate.record` compares against `expected_text(item)` from the manifest loaded now; `State.verified` stores no hash.
- **Reproduction.** `test_A7_record_compares_with_the_manifest_of_today_not_the_one_issued` and `test_A7_verified_stays_verified_after_the_caption_changes`.
- **Expected.** `next` stores a snapshot hash of caption, title, render and schedule. `record` compares the readback with that snapshot and refuses if the manifest changed in between. After verification, an edited item shows as `changed`.
- **Actual.** An agent can edit the caption to match whatever the platform shows and the readback "verifies". An edit after verification is invisible to `status` and `next`.
- **Impact.** The readback guarantee, the project's main promise, can be satisfied by editing the expectation.
- **Fix.** Content fingerprint per item (sha256 of caption, title, render hash, schedule, platform, account), stored on `next` and `record`.
- **Effort.** S.

### A2. Torn or glued log lines stop everything (medium)

- **Where.** `log.read_log` raises `LogError` on any bad line; `log.append` opens in append mode without checking the last byte.
- **Reproduction.** `test_A2_a_torn_last_line_stops_every_command_including_status` and `test_A2_append_after_a_missing_newline_glues_two_entries`.
- **Expected.** A torn final line (a crash mid-write) is reported, writes are refused, read-only commands still work, and a `doctor --repair` moves the fragment to a quarantine file with the owner's approval. `append` always starts on a new line.
- **Actual.** Every command exits 2, `status` included. A hand edit that drops the final newline makes the next append corrupt two entries.
- **Impact.** Fail-closed, which is the safe direction, but the only remedy is a manual edit of the safety log by an agent, which is the riskiest thing to hand an agent.
- **Effort.** S.

### A8. A pending item found live still blocks every upload (medium)

- **Where.** `state.replay` clears `pending` only in `_apply_record`.
- **Expected.** `reconcile` settles it from evidence. **Actual.** Only a `record` clears it.
- **Where.** `state.pending` clears only on a `record` for that item.
- **Reproduction.** `test_A8_a_pending_item_found_live_by_an_audit_still_blocks_next`.
- **Impact.** After a crash between upload and `record`, the only exits are to record `uploaded` with a readback (fine if the agent can find the post) or `error` (wrong, and reissues the item per A5). There is no `abandon` and no evidence-based settle.
- **Fix.** `reconcile` settles a pending item from a reading, writing the evidence it used.
- **Effort.** S.

### A9. Verified is permanent (medium)

- **Where.** `state._apply_record` sets `verified`; nothing removes it. `gate.next_item` and `validate.validate` trust it.
- **Expected.** A covering reading that shows the item failed or absent after its time moves it out of the done states.
- **Actual.** It stays verified.
- **Reproduction.** `test_A9_a_verified_item_later_failed_stays_verified`.
- **Impact.** Meta shows "Failed to publish" rows for scheduled posts that never went out (field report). `status` keeps counting such an item as verified, and `validate` stops warning about it once its time has passed.
- **Fix.** Separate `scheduled-verified` from `published-verified`. A covering reading that shows the item failed or absent after its time moves it to `failed` or `missing`, and `status` reports it.
- **Effort.** S.

### A11. Recorded platform ids are never checked (medium)

- **Where.** `gate.record` stores any `--platform-id`; `match.match` uses ids only to pair, never to report a miss.
- **Reproduction.** `test_A11_a_recorded_id_that_no_reading_shows_is_not_reported`: an id `thumbnail_7781` is recorded; the reading shows `1652663586002373`; the audit matches by caption and says nothing.
- **Field evidence.** On 16 December 2026, 11 of 12 Meta uploads were recorded with numbers taken from image file names, not post ids. The audit kept working because it fell back to slot and caption matching, which hid the problem. The real ids were found by hand later.
- **Expected.** The audit reports a recorded id that a covering reading does not show, and offers to record the observed id with the evidence.
- **Effort.** S.

### A14. `unblock` without `--kind` also lifts a restriction (medium)

- **Expected.** A restriction is lifted only by name. **Actual.** Every block is lifted.
- **Where.** `state.replay`: `[b for b in state.blocks if kind and b["kind"] != kind]` drops every block when `kind` is empty.
- **Reproduction.** `test_A14_unblock_without_kind_also_lifts_a_restriction`.
- **Impact.** The owner says "the caption is fixed, go on"; the agent runs `unblock` without a kind; a Meta restriction is lifted with it.
- **Fix.** `--kind` required when more than one block is active; a restriction needs its own unblock.
- **Effort.** XS.

### A15. An error that uploaded nothing takes a 24 h slot (medium)

- **Expected.** A refusal before any save takes no slot. **Actual.** It takes one.
- **Where.** `state._apply_record` counts every Meta `error` in `meta_uploads`.
- **Reproduction.** `test_A15_an_error_that_uploaded_nothing_takes_a_24h_slot`.
- **Field evidence.** On 15 December 2026 the Facebook link limit refused `post-industry-fr-fb` before anything was saved. It took one of 10 slots.
- **Impact.** Conservative today. Under the approved volume plan, "any Meta error record, whatever its code, resets the ramp baseline", so a link-limit refusal, which is a monthly content quota and not an integrity signal, would reset a week of clean history. **This is a challenge to the volume spec**, which should distinguish `composer-refused` from upload failures before it ships.
- **Effort.** XS once errors are classified.

### A12a. Readings of any age are accepted (medium)

- **Where.** `observed.load_reading` treats `read_at` as optional; `audit.run_audit` never compares it with now.
- **Expected.** An age limit per decision. **Actual.** No limit.
- **Reproduction.** `test_A12_a_two_month_old_reading_audits_without_a_warning`.
- **Impact.** An agent can audit with a file from an earlier day and report "nothing missing". `read_at` is optional and never compared with now.
- **Fix.** `read_at` required for `audit --apply`; readings older than a freshness limit (proposed 6 h for gate decisions, 7 d for reports) are refused or flagged. See [observation integrity](SECURITY_AND_RELIABILITY.md#observations-are-evidence-with-an-age).
- **Effort.** XS.

### A13. Nonexistent local times pass (low)

- **Where.** `timeutil.parse_local` attaches the zone without checking; `validate.validate` has no time check.
- **Reproduction.** `test_A13_validate_accepts_a_nonexistent_local_time`: `2027-03-28T02:30` in `Europe/Paris`, a time the clock skips, gives no finding. Ambiguous times (the repeated hour in October) are also accepted with `fold=0`.
- **Fix.** `validate` rejects nonexistent times and asks for an explicit offset on ambiguous ones.
- **Effort.** XS.

### A10. A log line without `ts` is a traceback (low)

- **Reproduction.** `test_A10_log_entry_without_ts_is_a_traceback`. `KeyError` is not caught in `cli.main`.
- **Fix.** Validate entry shape in `read_log` and report the line number. Also reject unknown `cmd` values that a future version marks as safety-relevant (see [mixed versions](TARGET_ARCHITECTURE.md#mixed-versions)).

### A16. No continuous integration (low)

- `.github/` holds only `ISSUE_TEMPLATE/platform-lesson.md`. Tests run only when a contributor remembers. A GitHub Actions matrix on Python 3.10 and 3.13 for Linux, macOS and Windows would cost about 3 minutes a pull request and stays within the owner's free-tier rule if it runs once per pull request and never on a schedule.

### A17. Live ffprobe test errors on a broken FFmpeg (low)

- `tests/test_ffprobe_live.py` skips only when the binaries are missing. A broken install (as here) errors the suite. Skip when `ffmpeg -version` exits non-zero.

## Gaps that are not defects yet

These are missing capabilities rather than wrong behaviour. They are inputs to the [roadmap](ROADMAP.md).

- **Lifecycle states are conflated.** The code knows `pending`, `verified` and "last audit says ok". It cannot express submitted, accepted, scheduled, caption verified, published, publication verified, failed, deleted or unknown. See [lifecycle](TARGET_ARCHITECTURE.md#lifecycle).
- **No approval record.** "Owner approved" is the agent's own flag (`--owner-approved`) or free text (`--reason`). The CLI cannot tell an owner's yes from an agent's guess. A plan hash approved once and checked at `next` is the minimal fix.
- **No emergency pause.** There is no single switch that stops every platform for every manifest.
- **Media checks are thin.** `validate` checks existence, duplicate hash per platform and account, a non-zero duration and size, the presence of a video stream, and a duration warning. Nothing checks audio, aspect ratio, resolution, codec, frame rate, black frames, silence or thumbnails. See [media validation](SECURITY_AND_RELIABILITY.md#media-validation).
- **Observation schema is trust-based.** An observed file has no page count, no account identity check and no evidence of completeness. Duplicated rows become `unplanned`. Truncated captions are handled well (`caption_complete`, `looks_truncated`).
- **Pacing exists for Meta only.** YouTube and X have no caps. The YouTube Studio and X web UIs have limits of their own that the planner does not record.
- **Two logs per channel are possible by design.** `--new-log` is required only for the first write. An agent that loses track of the log location can start another (A3).

## Areas reviewed with no defect found

- **Caption comparison.** NFC normalisation, whitespace folding, X URL masking and truncation markers are well tested (`tests/test_captions.py`). The ruling that an exact match beats a truncation marker is correct.
- **Pacing arithmetic.** Session cap, gap, rolling 24 h window and session break are correct for one writer (`tests/test_gate.py`, 13 tests).
- **Draft deletion.** Requires `--owner-approved`, a verified and live replacement, and never deletes the verified upload itself.
- **Secrets.** The CLI holds no credentials and makes no network calls. The log holds captions and platform ids, which are public once posted. Nothing to rotate.
- **Dependencies.** None beyond the standard library and optional `ffprobe`. No supply chain to audit.
- **Python versions.** 3.10, 3.11 and 3.13 pass apart from the FFmpeg test (see above). 3.12 is installed but was not run.
- **Narrow audits and variety warnings.** `variety.warnings_for` also reads `other_posts` from the last audit only, so a narrow audit drops unplanned posts from `next` warnings. Same cause as A12b; same fix.

## Hypotheses that need evidence

| Id | Hypothesis | How to confirm |
|---|---|---|
| H1 | On Windows, `zoneinfo` finds no time zone data without the `tzdata` package, which breaks "no packages to install" ([Python docs](https://docs.python.org/3/library/zoneinfo.html#data-sources)) | Run the suite on `windows-latest` in CI |
| H2 | The live channel's plugin copy 0.1.0 and a newer repo copy writing to the same log disagree on state, since replay ignores unknown `cmd` values | Replay a 0.3.0 log with 0.1.0 code in a test; no live run |
| H3 | Meta restricts per login across Pages, not per Page | Only one Page was observed. Do not test it on a live account |
| H4 | Business Suite list view drops rows past a scroll limit, so a reading can be silently incomplete | Count rows against the calendar view on a quiet week |
| H5 | `caption_ok` via slot match can pair the wrong language twin when one twin is missing | The build hand-over records this ruling; a test with two languages in one slot would show it |
| H6 | Drafts matched by caption alone attach to the wrong item when a caption repeats | Deferred in the build hand-over; add a test |
| H7 | X and YouTube web limits are never hit at the owner's volume | No evidence either way; record any refusal through `record --result error` |
| H8 | A ledger home outside the workspace (proposed in M1) is not writable under a host's sandbox (Claude Code sandboxing, Codex `workspace-write`), and a fail-closed planner would then refuse every write | Run the CLI under each host's sandbox before M1 ships; `$SOCIAL_PLANNER_HOME` inside the workspace is the fallback |

## Documentation accuracy

| Claim | Where | Finding |
|---|---|---|
| A restriction block is set for "any 'temporarily blocked'" | `SKILL.md` rules table | False, see A4 |
| "Python 3.10 or later" | README, `SKILL.md` | True on this machine for 3.10, 3.11, 3.13 |
| Codex and other hosts read `~/.agents/skills` | README | Plausible; see [provider integrations](PROVIDER_INTEGRATIONS.md#host-compatibility) for the sources |
| "The CLI never logs in, posts or deletes anything" | `SKILL.md` | True |
| Error records count toward limits | `SKILL.md` | True, and over-counts per A15 |
