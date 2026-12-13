# Social planner skill: design

Status: draft for owner review, 13 Dec 2026.

## Why

A creator schedules Shorts and Reels on YouTube, Facebook, Instagram and X. An agent does the uploads by driving the platforms' web UIs through a browser tool. Five failures came out of that work in one week:

- Meta error 1390008 (an account integrity restriction) after about 20 reel uploads in one day.
- Captions dropped when one reel went to Facebook and Instagram from one composer.
- 34 stale drafts left after scheduled reels were replaced.
- Days with nothing scheduled, found late.
- No Stories planned at all.

No free tool covers this. Buffer Free is the nearest, and it is limited to 3 channels with 10 queued posts each. This skill gives the agent a written plan to check against and a gatekeeper that enforces the pacing rules even when the agent forgets them.

## Goals

1. One manifest file holds every planned post.
2. `validate` catches bad input before any upload: missing or broken renders, empty captions, invalid dates, duplicates.
3. `audit` compares the manifest with what each platform shows and reports gaps per day, captionless posts, ghosts, stale drafts with a verified replacement, and missing Stories.
4. A gatekeeper hands out one upload at a time, enforces Meta pacing, requires a caption read back after every upload, and blocks on the first restriction error or caption mismatch.
5. Every state change is written to an append-only log, and all state is rebuilt from that log.
6. Claude Code and Codex can both use it through one `SKILL.md`.

## Non-goals

- No posting through platform APIs, and no stored credentials or tokens.
- No browser automation code. The agent reads the platforms with whatever browser tool it has and passes the result in as JSON.
- No deletion of anything. The CLI only prints a deletion list.
- No Buffer integration in v1. It is a later phase.
- No content generation of any kind, including images.

## Anti-goals

These count as failure even if everything else works:

- The tool retries after a restriction error, or makes retrying easy.
- An item counts as verified without its caption having been read back.
- A draft lands on the deletion list before its replacement is verified.
- The tool needs a paid service or an account.

## Constraints

- MIT licence. Python 3.10 or later, standard library only. `ffprobe` is the one external program, and only `validate` uses it.
- No dash punctuation in docs or output text.
- The repository will be public. The sample manifest and test fixtures are fictitious: no real channel, handle or video id.
- `SKILL.md` names no specific browser plugin. It describes what to read, not which tool to read it with.

## Approaches

| | Approach | Trade-off |
|---|---|---|
| A | Python CLI that enforces pacing from its log (`next` and `record`) | More code, but the rules hold even when the agent forgets them |
| B | Same reports, with pacing written only in `SKILL.md` | Simpler, but depends on the agent obeying, which is what failed |
| C | Node instead of Python | Works, but adds nothing |

The owner picked A on 13 Dec 2026.

## Layout

```
skills/social-planner/SKILL.md          instructions for the agent
skills/social-planner/planner.py        entry point
skills/social-planner/social_planner/   package (manifest, observed, audit, gate, log, media, report)
examples/manifest.json                  fictitious sample
examples/observed/*.json                fictitious platform readings
tests/                                  unittest suite
README.md, LICENSE
```

To install, copy or symlink `skills/social-planner` into `~/.claude/skills/` or `~/.codex/skills/`. The agent then runs `python3 <skill dir>/planner.py <command>`.

## Manifest

The manifest is a JSON file. Paths in it are relative to the manifest file.

```json
{
  "version": 1,
  "timezone": "Europe/Paris",
  "rules": {
    "meta_uploads_per_session": 3,
    "meta_gap_seconds": 120,
    "meta_uploads_per_24h": 10,
    "min_posts_per_day": {"youtube": 1, "facebook": 1, "instagram": 1, "x": 1},
    "stories_per_week": {"min": 1, "max": 2, "platforms": ["instagram", "facebook"]}
  },
  "items": [
    {
      "id": "tide-fr-instagram",
      "group": "tide-fr",
      "platform": "instagram",
      "account": "main",
      "kind": "reel",
      "render": "renders/tide-fr-meta.mp4",
      "caption": "…",
      "language": "fr",
      "scheduled": "2026-12-15T19:00",
      "link": "https://example.com/full",
      "story": false
    }
  ]
}
```

- Platforms: `youtube`, `facebook`, `instagram`, `x`.
- Kinds: `short`, `reel`, `video`, `post`, `story`.
- There is one item per platform post. A reel planned for both Facebook and Instagram is two items that share a `group`.
- `caption_file` may replace `caption`.
- `account` defaults to `main`. It separates Pages or profiles when a creator runs several.
- `story: true` is the same as `kind: story`.
- `link` on a story means it needs a link sticker. The Instagram API cannot add link stickers, so the plan marks those Stories for manual posting.
- `scheduled` is local time in `timezone`, or carries an explicit offset.

## Observed state

The agent reads one platform screen and writes what it sees:

```json
{
  "platform": "facebook",
  "account": "main",
  "read_at": "2026-12-13T20:45:00+01:00",
  "source": "Business Suite planner, list view",
  "range": {"from": "2026-12-14", "to": "2026-12-31"},
  "items": [
    {
      "platform_id": "optional",
      "status": "scheduled",
      "kind": "reel",
      "scheduled": "2026-12-15T19:00+01:00",
      "caption": "…",
      "caption_complete": true,
      "duration_s": 16.5,
      "has_link_sticker": false
    }
  ]
}
```

Status is one of `scheduled`, `published`, `draft`, `failed`. Only `scheduled` and `published` count as live. A `failed` row is a ghost: it is listed in the report but never fills a gap. `range` tells the audit which days the reading covers, so a day outside the range is not reported as empty.

## Matching manifest to observed

Platform UIs never show manifest ids, and the same slot can hold two languages, so time alone is not a key. Matching runs in this order on the same platform and account:

1. **Recorded id.** If the log holds a `platform_id` for the item from an earlier `record`, match on it.
2. **Slot plus caption.** Same scheduled minute and the same normalised caption.
3. **Slot plus duration.** Same minute, observed caption empty or different, and exactly one unmatched manifest item whose render duration is within 0.5 s. This is reported as matched but captionless or with the wrong caption.
4. **Slot.** One unmatched manifest item and one unmatched observed row left in the same minute are paired, and the caption check still applies.
5. **Ambiguous.** Anything else in a slot with several candidates is reported as ambiguous. The audit never guesses.

Caption normalisation: Unicode NFC, all no-break spaces (U+00A0, U+202F) become plain spaces, line endings become `\n`, runs of spaces collapse, and leading and trailing whitespace is trimmed. Comparison after normalisation is exact. A caption that matches the planned text exactly is verified. Otherwise, an observed caption with `caption_complete: false` or ending in a "more" marker is reported as unreadable rather than wrong, and the agent must open the post and read the full text.

## Commands

All commands take `--manifest PATH`. Reports print as text by default, or as JSON with `--json`.

| Command | Writes | What it does |
|---|---|---|
| `validate` | nothing | Checks schema, ids, dates and timezone, empty captions, past dates on items that neither the log nor the last audit confirms (warning), render existence and `ffprobe` duration, size and codec. Also checks per-platform duration limits (configurable defaults) and duplicate renders: the same SHA-256 on the same platform and account under two ids is an error. |
| `audit OBSERVED...` | log entry | Matches the manifest to the observed files and reports missing items, days below `min_posts_per_day`, captionless or wrong-caption items, ghosts, unplanned live posts, and Story weeks below the minimum. |
| `drafts OBSERVED...` | log entry | Builds the deletion list (see Drafts). |
| `stories` | nothing | Shows Story coverage per ISO week and marks linked Stories as manual. |
| `session start` / `session end` | log | Opens or closes an upload session. |
| `next [--platform P]` | log | Issues the next item to upload, or refuses with a reason. |
| `record ID --result uploaded --caption-readback TEXT [--platform-id X]` | log | Records an upload and verifies its caption. |
| `record ID --result error --error-code CODE [--message TEXT]` | log | Records a failed upload. |
| `record ID --result draft-deleted --owner-approved` | log | Logs a deletion the owner approved and the agent carried out. |
| `unblock --reason TEXT` | log | Clears a block. `SKILL.md` allows this only on the owner's explicit instruction in chat. |
| `status` | nothing | Shows the session, block state, pending item and counts. |
| `log [--tail N]` | nothing | Prints log entries. |

## Gatekeeper rules

State is rebuilt from `planner-log.jsonl`, which sits next to the manifest. These rules apply to Meta platforms (Facebook and Instagram):

- `next` refuses if any of these is true:
  - no session is open
  - an issued item has no `record` yet
  - 3 uploads already happened in the session
  - the last upload ended less than 120 s ago
  - 10 uploads already happened in the last 24 h
  - a block is active
- Each platform post counts as one upload. A reel to Facebook and Instagram is two uploads, issued one at a time, each with its own caption check. Cross-posting from one composer is what dropped captions, so `next` never issues a pair.
- A `record` with error code 1390008, or any code listed in `rules.restriction_codes` (default `["1390008", "368"]`), sets a block. The block survives sessions until `unblock`. The CLI has no retry command, and `SKILL.md` forbids retrying a restriction.
- A `record --result uploaded` whose readback does not match the manifest caption sets a block of kind `caption-mismatch`. The item stays unverified.
- An item is verified only by a `record` whose normalised readback matches.

YouTube and X follow the one-at-a-time and readback rules, without the session cap or the gap.

Scope of counters and blocks:

- The Meta counters (per session, gap, per 24 h) are one budget across Facebook and Instagram and across every account in the manifest, because one person's Meta login drives all of them.
- A restriction block stops every Meta upload. YouTube and X can continue.
- A caption-mismatch block stops every upload on every platform, because the cause may be the agent's own handling of captions.
- Error records count toward the caps, because Meta saw the attempt.
- A new session cannot start until `rules.meta_session_break_minutes` (default 60) after the last Meta upload of any earlier session. Without this, ending and restarting a session would reset the per-session cap. A session cannot end while an item is pending.

Recovery after a mismatch: once the caption is fixed in the platform UI, `record ID --result caption-fixed --caption-readback TEXT` verifies the item and clears the block if the readback matches. It is refused for an item with no recorded mismatch. A caption edit is not an upload and does not count toward the caps.

What the readback compares:

- Facebook, Instagram, X: the post text. On X, every URL is compared as a placeholder, because X rewrites links to t.co.
- YouTube: the description, plus the title when the item has a `title` field.
- `link` is not appended to the caption. When it is set, `validate` checks that the caption contains it (except on X, where the URL is still checked in the manifest text).

`next` picks the earliest scheduled item that is not verified, not issued, and not matched live with the right caption in the latest audit. It returns the item id, render path, caption, schedule and the readback instruction.

## Dry run and the log

Every command that changes state (`session`, `next`, `record`, `unblock`) is a dry run by default: it prints the entry it would write and writes nothing. `--apply` writes it. Reports are read-only, but `audit` and `drafts` append a summary entry when run with `--apply`, so `next` can use the latest audit. Each log line is one JSON object with a timestamp, command, arguments, result and the tool version. The log is append-only, and the CLI never rewrites it. An `--apply` command refuses to create a missing log unless `--new-log` is passed, so a moved or deleted log cannot silently reset the counts and blocks.

## Drafts

A draft is on the deletion list only when all four hold:

1. It is observed with status `draft`.
2. It matches a manifest item, by recorded old `platform_id` or by platform, account and normalised caption.
3. That manifest item, or the item named in its `replaces` field, has a verified upload in the log.
4. The verified replacement is live in the same audit.

Each line on the list names the draft (platform, account, caption start, old slot, id if known) and its replacement (manifest id, slot, platform id). Drafts that fail any condition appear in a "keep" section with the reason. The CLI deletes nothing. The agent shows the list, waits for the owner's yes in chat, deletes in the UI, and records each deletion with `--owner-approved`.

## Stories

`stories` counts live and planned Stories per ISO week per platform in `stories_per_week.platforms` and flags weeks below `min` or above `max`. With observed files, it covers the weeks of their ranges and only the platforms they read. Without them, it covers the current week up to the last planned item. A Story with a `link` is marked "manual: link sticker", for Business Suite or the phone app.

## What SKILL.md tells the agent

- Run `validate` before any upload work, then read each platform (full list view, every status, the full caption text) and write the observed JSON.
- Run `audit`, show the report, and ask before acting.
- Upload loop: `session start --apply`, then `next --apply`, then upload one item in the UI, then read the saved caption back from the platform, then `record --apply`. Stop when `next` refuses.
- On a restriction error: stop, report, never retry, and wait for the owner.
- On a caption mismatch: stop, report, and fix it only with the owner's go-ahead.
- Drafts: show the list and delete only after the owner's explicit yes.

## Testing

stdlib `unittest`, run with `python3 -m unittest`. `ffprobe` sits behind an injectable runner, so tests need no media files. One test file covers `ffprobe` against a generated file and is skipped when `ffprobe` is missing. The clock is injectable, so pacing tests run instantly. Fixtures cover a slot holding EN and FR, captionless rows, ghosts, truncated captions, French no-break spaces, and a restriction block that survives a new session.

## Builder calls

These are mine to make. The owner can override any of them.

- Meta caps are 3 per session, 120 s apart and 10 per rolling 24 h. The owner only named the first two. The 24 h cap stops a run of new sessions from repeating the 20-a-day pattern.
- The default restriction codes are 1390008 and 368.
- The default duration limits come from each platform's public docs. They are warnings, not errors, and can be changed under `rules.duration_limits`.
- The skill is named `social-planner`.
- Counter scope, block scope, mismatch recovery, readback fields and the past-date rule, as set out above.
