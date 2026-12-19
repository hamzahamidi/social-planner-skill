<img src="assets/icon.png" alt="social-planner icon" width="96">

# social-planner

`social-planner` is a free, open-source agent skill for creators who schedule Reels, Shorts, Stories and posts on a Facebook Page, an Instagram professional account, YouTube and X through those platforms' own web UIs. It works with Claude Code, Codex and other hosts that read Agent Skills.

The skill is a `SKILL.md` that tells the agent how to work, plus a small Python CLI that the agent runs. The CLI never logs in, posts or deletes anything. The agent does that in the browser the creator is already signed in to. The CLI checks the plan, compares it with what each platform shows, and decides whether the next upload may go ahead.

## Why

Scheduling dozens of Reels and Shorts by driving a browser goes wrong in the same few ways:

- **Meta restrictions.** After about 20 Reel uploads in a day, Meta Business Suite answers with error 1390008 ("You're temporarily blocked"), and retrying makes it worse.
- **Lost captions.** A caption is lost when one Reel goes to Facebook and Instagram from one composer, and the "scheduled" toast hides it.
- **Stale drafts.** Replacing scheduled Reels leaves drafts and "Failed to publish" rows that look like coverage but publish nothing.
- **Unnoticed gaps.** Empty days go unnoticed until they pass.
- **No Stories.** Stories get forgotten because nothing plans them.
- **No variety.** Empty days get filled one product or series at a time, so followers see the same thing for days.

The planner turns each of these into a check or a refusal.

## What it does

| Command | Purpose |
|---|---|
| `validate` | Checks the manifest before any upload: missing or broken renders (`ffprobe` duration, size and codec), empty captions, invalid or past dates, and the same video reused on one account |
| `audit` | Compares the manifest with what the agent read on each platform. Reports missing posts, days below your minimum, captionless or wrong captions, ambiguous rows, ghosts and unplanned posts |
| `drafts` | Lists drafts whose replacement is verified and live, each with its replacement, plus the drafts to keep and why. It deletes nothing |
| `stories` | Story coverage per week, with the ones that need a link sticker marked as manual |
| `mix` | Posts per topic per week on each platform and account. Give it observed files to include what is already live |
| `session`, `next`, `record` | The upload gate. It issues one upload at a time, paces Meta, and verifies the caption read back from the platform |
| `commands` | Every command with its effect: `read` changes nothing, `write` appends to a log, `destructive` can remove or rewrite state (`doctor --repair`, `--break-lock`). Each command's `--help` states it too |
| `diff` | The manifest against what the platform shows: to upload, live as planned, live with a different caption, failed, recorded but not seen, and posts that are not in the manifest |
| `plan`, `approve` | `plan` lists what `next` would issue, in order, with a hash. `approve` records the owner's name against that hash. With `rules.approval: "hash"`, `next` refuses an item outside the approved plan or changed since, render file included |
| `pause`, `resume` | Stop `next` for every manifest in the planner home, and lift that stop. Both need the owner's reason |
| `unblock`, `status`, `log` | Lift a block on the owner's word, see where things stand, and read the action log |

**Meta pacing rules (defaults):**
- at most 3 uploads per session
- at least 120 s between uploads
- at most 10 uploads in any 24 h
- at least 60 minutes between sessions
- error records count toward these limits, except a known composer refusal (Facebook's monthly link limit) recorded with `--outcome none`

**Blocks:**
- A restriction error (1390008, 368, or `temporarily-blocked` for a block message without a code) blocks Meta uploads until the owner says otherwise.
- A caption that does not match its read-back blocks every upload.
- There is no retry command.

**Defaults that apply everywhere:**
- Commands that change state are dry runs until you add `--apply`.
- Every applied action, refusal and audit is appended to `planner-log.jsonl` next to the manifest.
- All state is rebuilt from that log, so a restarted agent cannot forget a block.
- Keep one manifest, and so one log, per Meta login. The Meta limits count everything in one log. A missing log is refused unless `--new-log` is passed on first setup.

## Install

You need Python 3.10 or later, and `ffprobe` from [FFmpeg](https://ffmpeg.org/download.html) for `validate`. There are no Python packages to install, except on Windows, which ships without a time zone database: run `python -m pip install tzdata` once.

**Claude Code**, as a plugin from this repository:

```bash
claude plugin marketplace add hamzahamidi/social-planner-skill
```

```bash
claude plugin install social-planner@social-planner
```

Or copy the skill folder into your personal skills:

```bash
cp -R skills/social-planner ~/.claude/skills/
```

**Codex and other [Agent Skills](https://agentskills.io/specification) hosts** read `~/.agents/skills`. This repository packages the skill folder only, with no Codex or Gemini plugin manifest:

```bash
mkdir -p ~/.agents/skills && cp -R skills/social-planner ~/.agents/skills/
```

## Quick start with the example

The `examples/` folder holds a fictitious channel with problems planted for you to find.

```bash
cp examples/planner-log.sample.jsonl examples/planner-log.jsonl
```

```bash
python3 skills/social-planner/planner.py --manifest examples/manifest.json --no-probe audit examples/observed/*.json
```

```bash
python3 skills/social-planner/planner.py --manifest examples/manifest.json --no-probe drafts examples/observed/*.json
```

The audit reports these planted problems:
- one missing Reel and the day it leaves empty
- one "Failed to publish" ghost
- one captionless Reel
- one week with no Story

The example readings are dated 14 December 2026, so the audit also lists them under "Readings to redo". A real reading must be less than 24 hours old for `audit --apply`.

The drafts list offers one stale draft for deletion, with its replacement. Delete `examples/planner-log.jsonl` afterwards.

## The manifest

```json
{
  "version": 1,
  "timezone": "Europe/Paris",
  "rules": {"min_posts_per_day": {"instagram": 1}},
  "items": [
    {
      "id": "tide-1-fr-ig",
      "platform": "instagram",
      "kind": "reel",
      "render": "renders/tide-1-fr-ig.mp4",
      "caption": "La marée haute revient toutes les 12 h 25 environ.",
      "language": "fr",
      "scheduled": "2026-12-15T19:00"
    }
  ]
}
```

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Unique id for this one platform post |
| `platform` | yes | `youtube`, `facebook`, `instagram` or `x` |
| `kind` | yes | `short`, `reel`, `video`, `post` or `story` (`"story": true` works too) |
| `scheduled` | yes | Local time in `timezone`, or ISO with an offset |
| `caption` or `caption_file` | yes, except Stories | The exact text to post. A file path is relative to the manifest |
| `render` | for video | Path to the video, relative to the manifest |
| `language` | no | Free text, for your own reading |
| `account` | no | Defaults to `main`. Use it when you run several Pages or profiles |
| `group` | no | Ties together the same video on several platforms |
| `title` | no | YouTube title, checked in the read-back |
| `link` | no | `validate` checks the caption contains it. On a Story it marks a link sticker, which you post by hand |
| `topic` | no | What the post is about, such as a product or series. The variety rules count it |
| `expires` | no | Local time after which `next` never issues the item, such as the end of an offer |
| `replaces` | no | Id of the item this one replaces, so its old draft can be listed |

### Logins

Meta counts uploads per login, so the planner does too. Name the login each account posts through:

```json
"accounts": {"main": {"login": "meta-nextvariable", "handle": "@nextvariable"}}
```

`handle` is optional. When it is set, a reading whose `account_handle` differs is refused, so a reading of the wrong account never counts.

Every manifest that names the same login shares one session, one reservation, one 24 h count and one restriction, wherever its folder is. A manifest that names none uses `meta-default`, which every such manifest shares. A login is lower case letters, digits, dots, dashes and underscores. All Facebook and Instagram items in one manifest must use one login.

### Where the history lives

Each manifest keeps its full history in `planner-log.jsonl` next to it. Facebook and Instagram pacing lives in a ledger per login, under `$SOCIAL_PLANNER_HOME` (default `~/.local/state/social-planner`, or `%LOCALAPPDATA%\social-planner` on Windows):

- `ledgers/<login>.jsonl`: every Meta reservation, upload, error, session and restriction for that login.
- `lock`: held by one writing command at a time, so two agents can never both be handed an item.
- `quarantine/`: incomplete lines that `doctor --repair` moved out of a log.

`doctor` reports the home, the ledger, a held lock, an unmigrated log and a log written by a newer version, with exit code 1 when anything needs attention.

### Upgrading from 0.3.0 or earlier

A log written before the ledger existed still holds the Meta uploads and blocks of the last 24 hours. Until they are copied, read commands warn and writing commands refuse. Between sessions, run once per manifest:

```bash
python3 skills/social-planner/planner.py --manifest manifest.json doctor --migrate --apply
```

It copies those entries into the login ledger and changes nothing in `planner-log.jsonl`. Running it again copies nothing new.

Upgrade every installed copy first: an older copy does not read the ledger, so it would not see uploads made through another manifest. Then migrate every manifest on a login before the first upload from any of them. An unmigrated log is only counted when its own manifest is the one running.

### Rules

These rules can be overridden under `rules`, with their defaults:

| Rule | Default |
|---|---|
| `meta_uploads_per_session` | 3 |
| `meta_gap_seconds` | 120 |
| `meta_uploads_per_24h` | 10 |
| `meta_session_break_minutes` | 60 |
| `restriction_codes` | `["1390008", "368", "temporarily-blocked"]` |
| `min_posts_per_day` | per platform, off by default |
| `stories_per_week` | `{"min": 1, "max": 2, "platforms": ["instagram", "facebook"]}` |
| `max_consecutive_per_topic` | off. `1` means the same topic never runs twice in a row |
| `max_posts_per_day` | per platform, off by default, such as `{"youtube": 1}` |
| `approval` | `"none"`. `"hash"` makes `next` require an approved plan. `validate` warns while it is `"none"`; `"hash"` becomes the default in the next minor release |
| `link_quota` | off. `{"facebook": 8}` makes `next` refuse a ninth Facebook post with a link in one calendar month, counted across every manifest on the login. Stories with a link do not count. `validate` warns about a month that plans more than the [registry](docs/requirements.md) value either way |
| `max_topic_share` | off. `{"share": 0.6, "days": 14, "min_posts": 4}` caps a topic at 60% of any 14 days that hold at least 4 posts. `days` and `min_posts` default to those values |
| `duration_limits` | per platform and kind, warnings only. See [platform notes](docs/platform-notes.md) |

## Keeping a mix of topics

Give each item a `topic`, set the limits you want, and the planner flags a calendar that repeats itself:

```json
"rules": {
  "max_consecutive_per_topic": 1,
  "max_posts_per_day": {"youtube": 1},
  "max_topic_share": {"share": 0.6}
}
```

- The rules apply to each platform and account separately. Stories do not count.
- Two topics that strictly alternate can pass 50% in a window with an odd number of posts, so leave some room in `share`.
- `validate` checks the manifest alone and fails on a broken rule.
- `audit` also counts live posts that are not in the manifest. Label those with `topic` in the observed file. Posts without a topic are listed, because the rules cannot count them.
- `next` warns when the item it issues breaks a rule, and still issues it. It remembers the live posts from the last `audit --apply`.

Without `topic` and these rules, nothing changes.

## How the audit matches posts

Platforms never show your manifest ids, and two languages often share a time slot. So the audit matches in this order:
1. the platform id recorded at upload
2. the same minute and the same caption
3. the same minute and a render duration within 0.5 s
4. the only planned post left in that minute

Anything else is reported as ambiguous rather than guessed. Captions are compared after Unicode normalisation, with no-break spaces turned into plain spaces and whitespace runs collapsed. On X, links are masked because X rewrites them.

## Safety rules the agent follows

`SKILL.md` holds the full list. The CLI enforces the core of it:
- Never retry a restriction.
- Never upload to Facebook and Instagram from one composer.
- Never call a post verified until its saved caption has been read back in full.
- Never delete a draft without the owner's explicit yes.
- Never hand out a second item while one is reserved on the same Meta login, from any manifest.

## Learn from each other

[docs/platform-notes.md](docs/platform-notes.md) collects what is known about each platform's limits, with a source for every line. If you hit a new limit, error code or quirk, open a "Platform lesson" issue. [CONTRIBUTING.md](CONTRIBUTING.md) explains how lessons become defaults.

## Prior art

- [Postiz](https://github.com/gitroomhq/postiz-app) (AGPL-3.0) is a full self-hosted scheduler with an API, MCP server and agent skill.
- [Mixpost](https://github.com/inovector/mixpost) (MIT) is a self-hosted Laravel scheduler that keeps a caption version per account.
- [Buffer](https://buffer.com/pricing) has a free tier: 3 channels and 10 queued posts each.

This project does not compete with any of them. It audits and paces the scheduling you already do by hand or through an agent, with no server, no account and no API keys. Buffer integration is a possible later phase.

## Development

```bash
python3 -m unittest
```

The `ffprobe` test generates a 1 s clip and runs only when `ffmpeg` and `ffprobe` are installed.

## License

[MIT](LICENSE)
