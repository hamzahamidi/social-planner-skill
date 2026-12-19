# Safety and reliability

How a post gets from a plan to a verified publication without duplicates, silent losses or a platform restriction, and what the planner does when any step goes wrong. It builds on the [target architecture](TARGET_ARCHITECTURE.md) and fixes the findings in the [audit](REPOSITORY_AUDIT.md).

**The promise, stated honestly.** social-planner cannot promise exactly-once publishing. A browser tab can close after the platform saved a post and before anyone saw the toast. What it can promise is **at-most-once issuing**: the gate never hands out an item twice without a reconcile that looked for it and an owner who said retry. Duplicates then need a human decision, which is the right place for them.

## The flow

Modelled on infrastructure deployment: nothing changes until a plan is computed, shown and approved, and nothing counts as done until it is read back.

```mermaid
flowchart LR
  V[validate] --> P[plan] --> D[diff] --> AP[approve] --> X[publish loop] --> VE[verify] --> R[reconcile] --> RE[report]
  X -.->|error| R
  R -.->|owner retry| X
```

| Step | Command | What it does | Writes |
|---|---|---|---|
| Validate | `validate` | Manifest shape, media checks, requirements registry, policy dry run | nothing |
| Plan | `plan` | Which items would be issued, in what order, in which sessions, with the caps that apply; refuses on any error | nothing |
| Diff | `diff OBSERVED...` | Plan against what the platforms show: to create, already live, changed, unplanned, failed | nothing |
| Approve | `approve --by "owner words"` | Stores the plan hash and the owner's words | item log |
| Publish | `next`, `record` (existing) | One item at a time under the lock, only if its fingerprint is in the approved plan | both logs |
| Verify | `verify OBSERVED...` | Alias for `audit --apply` limited to submitted items; moves them to `scheduled_seen` or `published_seen` | item log |
| Reconcile | `reconcile OBSERVED...` | Settles `reserved`, `unknown` and `submitted` items from fresh evidence; proposes, never retries | item log |
| Report | `report` | Lifecycle counts, gaps, blocks, next allowed upload time, failures | nothing |
| Doctor | `doctor` | Lock, ledger, torn tails, schema versions, log location, ffprobe health | only with `--repair` |

Existing commands stay. `audit` keeps its name and output; `verify` is a narrower entry point. `plan` and `diff` are new read-only commands; `approve`, `reconcile` and `doctor` are new writers.

## Atomic reservation

- **Under one lock.** `next --apply` takes the home lock, re-reads both logs, decides, appends a `reserve` entry and releases. A second agent waiting on the lock then sees the reservation and refuses (fixes A1).
- **Operation id.** Each reservation gets `op_<random>`. `record` must quote it. A record for a stale operation id refuses.
- **Lease.** A reservation lasts 30 minutes by default. An expired lease does not free the item: it moves to `unknown`, because the agent may have uploaded before it died.
- **Fingerprint.** The reservation stores the item's content fingerprint. `record` compares the readback with that snapshot, not with the manifest as it is now (fixes A7).

## Concurrent agents

| Situation | Behaviour |
|---|---|
| Two agents, one manifest | One reservation at a time per login; the other gets "item X reserved by op_..., wait" |
| Two manifests, same login | Same ledger, same caps (fixes A3) |
| Agent on YouTube while another holds a Meta reservation | Allowed: reservations are per login, not global. Today a single `pending` blocks every platform |
| An old 0.1.0 copy writing to a log the new code also uses | New code sees entries without `schema` after its own and refuses writes until `doctor` explains (see [mixed versions](TARGET_ARCHITECTURE.md#mixed-versions)) |

## Duplicate prevention

Four independent checks, so one failing is not enough to post twice:

1. **Lifecycle.** Nothing at `unknown` or later is issued again by `next` (fixes A5, A6).
2. **Evidence memory.** Live evidence is kept per item and per platform, not replaced by the latest audit (fixes A12b).
3. **Render hash.** `validate` already refuses the same render twice on one platform and account. `next` repeats the check against every `submitted` item in the ledger, across manifests.
4. **Caption check before issue.** If the latest fresh reading for that login shows a live post whose caption matches the item, `next` refuses and asks for `reconcile`.

## Cross-manifest account quotas

- **Login identity.** Every account in a manifest names its `login`. The Meta caps (per session, gap, 24 h, the ramp from feat/volume-ramp) are counted per login.
- **Account identity check.** An observed file carries `account_handle` as read from the page header. `audit` refuses a reading whose handle differs from the manifest's declared handle for that account. This catches the agent reading the wrong Page.
- **Per-platform caps.** The volume spec's 7 per platform per 24 h are per login too.

## Errors fail closed

Every error is classified. The class, not the code, decides what happens.

| Class | Examples | Counts as upload | Blocks | Lifted by |
|---|---|---|---|---|
| `restriction` | 1390008, 368, "temporarily blocked", "action blocked", "we limit how often" | yes | every provider on that login | owner `unblock --kind restriction` |
| `auth` | logged out, wrong account shown, 2FA prompt, token expired | no | that login | owner signs in; `unblock --kind auth` |
| `rate-limit` | provider or API 429 with a reset time | no | that login until the reset time | time |
| `composer-refused` | Facebook link limit, file too long, unsupported format, before any save | no | that item | content fix |
| `content-rejected` | removed after posting, policy notice | yes | that item, plus a warning on the login | owner |
| `transient` | network error before submit, page did not load, with the agent sure nothing was saved | no | nothing | retry after the gap |
| `unknown` | anything else, or anything where the agent is not sure whether it saved | yes | that login | `reconcile`, then owner |

- **Default is `unknown`.** An error without a code and without a matching message pattern is `unknown` (fixes A4).
- **Patterns are data.** `errors.json` holds codes and message regexes per platform and provider, each with a source and a date, like the [requirements registry](PLATFORM_REQUIREMENTS.md). Contributors add patterns from field reports through the existing [platform lesson](../../.github/ISSUE_TEMPLATE/platform-lesson.md) template.
- **Outcome is separate from class.** `record --result error --outcome none|unknown`. `none` requires the agent to state the evidence ("composer still open with Schedule disabled"). Without `--outcome`, it is `unknown`.
- **The ramp only resets on signals.** Under the volume rules, `restriction`, `content-rejected` and `unknown` reset the ramp baseline; `composer-refused`, `auth` and `transient` do not (fixes A15 and amends the volume spec).

## Crash recovery and unknown outcomes

```mermaid
flowchart TD
  C[crash or closed tab] --> S{state on restart}
  S -->|reservation, lease live| W[status shows op and its age]
  S -->|lease expired| U[unknown]
  W --> R[reconcile with a fresh reading]
  U --> R
  R -->|found, caption matches| OK[submitted_ok]
  R -->|found, caption differs| MM[caption_mismatch]
  R -->|absent from a complete reading after 15 min| AB[absent: owner may retry]
  R -->|reading incomplete or stale| ST[stays unknown]
```

- **Reconcile never retries.** It only moves an item to a state backed by evidence, and writes the evidence file name and its `read_at`.
- **Absence needs completeness.** "Not found" counts only when the reading covers the slot, declares `complete: true`, is younger than the freshness limit, and was taken at least 15 minutes after the reservation (Meta's list can lag; the 15 minutes is a starting value to tune from field reports).
- **Retry is the owner's.** `retry ITEM --reason "owner words"` moves an `absent` item back to `approved`. The reason is logged.

## Approval snapshots

- **What is approved.** The plan hash: sha256 over the sorted fingerprints of the items in the plan plus the rules in force.
- **Immutable.** `approve` appends `{plan_hash, items, by, at}`. It is never edited.
- **Edits after approval.** Any item whose fingerprint is not in an approved plan is refused by `next` with "changed since approval". Re-run `plan`, show the diff, `approve` again. Removing an item does not need re-approval; adding or changing one does.
- **Honest limit.** The CLI cannot tell the owner's words from the agent's. `--by` is an audit trail, not an authentication. An owner who wants more can set `rules.approval: "file"`, which requires an `approval.txt` the owner writes by hand containing the plan hash. That is optional and documented as friction.

## Caption and media integrity

- **Caption.** Readback compared with the reserved fingerprint's caption. Existing normalisation stays. Facebook and Instagram list views flatten line breaks (field report, 14 December 2026), so the comparison allows a `linebreaks: "ignore"` mode per reading source, recorded in the verdict.
- **Title.** YouTube titles compared separately, not concatenated, so a title error is reported as a title error.
- **Media.** The render hash at reservation is stored. If the file changes between `next` and `record`, `record` refuses.

## Media validation

Split by who can judge: code, with a fixed threshold, or a model or person, with a recorded opinion.

| Check | Kind | How | Severity default |
|---|---|---|---|
| File exists, size > 0 | deterministic | `os.stat` | error |
| Same render twice on one platform and account | deterministic | sha256 (exists) | error |
| Container and codec allowed for the platform | deterministic | ffprobe vs requirements registry | error |
| Duration within platform range | deterministic | ffprobe vs registry | error for hard limits, warning for policy |
| Resolution, aspect ratio, frame rate | deterministic | ffprobe vs registry | warning |
| Audio stream present | deterministic | ffprobe | warning, error if `rules.require_audio` |
| Silence (whole clip or over N s) | deterministic | `ffmpeg -af silencedetect` | warning |
| Black frames at start or end | deterministic | `ffmpeg -vf blackdetect` | warning |
| Decode errors | deterministic | `ffmpeg -v error -i f -f null -` | error |
| moov atom at front (Instagram API) | deterministic | ffprobe format tags | warning, provider-specific |
| Stale render (older than its caption file or source) | deterministic | mtime comparison, optional | warning |
| Thumbnail present and in spec | deterministic | file and ffprobe | warning |
| Safe areas (text under UI chrome) | AI judgment or person | frame grabs at fixed times, reviewed | note |
| Language of speech matches `language` | AI judgment | local transcription (optional) | note |
| Burned-in subtitles readable, spelled right | AI judgment | frame grabs | note |

- **Deterministic checks run in `validate`.** Each one that needs FFmpeg degrades to `unchecked` with a warning when FFmpeg is missing or broken, never to a pass.
- **AI-judgment checks never block.** They produce notes with the model or person that made them. A note can be promoted to a block only by the owner adding it to `rules`.

## Observations are evidence with an age

Every gate decision that relies on a reading checks it first.

| Risk | Rule |
|---|---|
| Stale | `read_at` required for `--apply`. Gate decisions (reconcile, caption check before issue) need readings under 6 h old; reports accept 7 d and print the age |
| Truncated caption | Existing: `caption_complete: false` and truncation markers give "unreadable", never "ok" |
| Wrong account | `account_handle` must match the manifest's declared handle |
| Missing pages | `complete: true` and `rows_seen` required for absence decisions; without them, absence is "not seen", never "absent" |
| Duplicated rows | Two rows with one `platform_id` are merged and reported |
| Misclassified status | Row status is copied as shown (existing rule); a `scheduled` row past its time is reported as "late or misread" |
| Misread id | A recorded id that a complete covering reading does not show is reported (fixes A11) |
| Narrow audit | Evidence is per platform and account; an audit only updates what it read (fixes A12b) |

## Manual actions outside the planner

The owner will post, delete and edit by hand. The planner treats that as normal.

- A live post that matches an item's fingerprint by caption and slot settles that item at `scheduled_seen` with `source: "observed"`.
- An unplanned post is reported and counted toward variety rules (existing) and, from the ledger's point of view, toward nothing: the planner cannot know when a hand upload happened, so it does not guess a pacing count. `record-external ITEM` lets the agent log a hand upload with its time when it is known.

## Restriction recovery

1. A `restriction` record blocks the login for every provider.
2. `status` shows the block, its time, the item and the message.
3. The agent stops and reports. It never schedules a retry (existing rule, now enforced for uncoded errors too).
4. The owner decides. `unblock --kind restriction --reason "owner words"` lifts it. Per the volume rules, the cap restarts at its starting value.
5. `--kind` is required whenever more than one block is active (fixes A14).

## Emergency pause

`pause --reason TEXT` writes a `pause` entry to every ledger in the home. Every `next` refuses until `resume --reason TEXT`. It is one command for "stop everything, everywhere", which today needs a restriction on each login.

## Expired content

`expires` on an item makes `next` refuse after that time, and `plan` lists it. A sale, a launch day or a news hook can no longer be posted late by a backlog.

## Time zones and DST

- Manifest times are local to `timezone`, as today.
- `validate` rejects a local time that does not exist (fixes A13) and requires an explicit offset for one that occurs twice.
- All ledger times are stored with their offset; the 24 h window and quiet hours are computed on absolute time, quiet hours on local time.
- Readings from a platform that shows a different time zone than the manifest carry `timezone` so slots compare correctly.

## Partial batch failures

A batch is a sequence of single-item operations, so partial failure is the normal case. After any refusal or error, `report` lists per item: done, unknown, refused with reason, not started. The agent reports that table.

The next run starts from the lifecycle states, never from the batch's position.

## Audit history

The two logs are the audit history: every decision, refusal, approval, evidence file and owner reason, with time, version and schema. `log --item ID` prints one item's history. Nothing is ever rewritten; `doctor --repair` moves fragments to `quarantine/`, never deletes.

## Threat model in short

| Threat | Mitigation | Residual |
|---|---|---|
| Agent posts twice | Lock, lifecycle, evidence memory, render hash | Owner-approved retry of a post that existed but was not visible |
| Agent bypasses a restriction with another tool or account | Restriction is per login across providers; `SKILL.md` forbids other accounts | An agent that ignores the CLI entirely; out of the CLI's reach |
| Agent fakes approval | Approval hash plus optional owner-written file | Self-attested by default; documented |
| Agent edits the expectation to fit the readback | Fingerprint at reservation | An agent that edits the log; detectable by hash chain (later, optional) |
| Secrets leak | CLI holds none; provider tokens stay in the host or provider | Captions and ids in logs are public once posted; drafts are not, so the home is user-only (`0700`) |
| Wrong account | Handle check on readings; login per account | An agent that writes a false handle |
