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
| `audit` | Compares the manifest with what the agent read on each platform. Reports missing posts, posts moved to another time, days below your minimum, captionless or wrong captions, ambiguous rows, ghosts and unplanned posts |
| `drafts` | Lists drafts whose replacement is verified and live, each with its replacement, plus the drafts to keep and why. It deletes nothing |
| `stories` | Story coverage per week, with the ones that need a link sticker marked as manual |
| `mix` | Posts per topic per week on each platform and account. Give it observed files to include what is already live |
| `session`, `next`, `record` | The upload gate. It issues one upload at a time, paces Meta, and verifies the caption read back from the platform |
| `weekly` | Which targets on Meta's Weekly plan card fit under the pacing rules before the plan ends. Ad tasks are skipped |
| `commands` | Every command with its effect: `read` changes nothing, `write` appends to a log, `destructive` can remove or rewrite state (`doctor --repair`, `--break-lock`). Each command's `--help` states it too |
| `diff` | The manifest against what the platform shows: to upload, live as planned, moved to another time, live with a different caption, caption unreadable, failed, recorded but not seen, and posts that are not in the manifest |
| `plan`, `approve` | `plan` lists what `next` would issue, in order, with a hash. `approve` records the owner's name against that hash. With `rules.approval: "hash"`, `next` refuses an item outside the approved plan or changed since, render file included |
| `pause`, `resume` | Stop `next` for every manifest in the planner home, and lift that stop. Both need the owner's reason |
| `metrics`, `experiment` | Import results from YouTube Studio and Business Suite exports or a dashboard reading, compare posts only at the same age (24 h, 7 d or 30 d), check an import against its source, and write a hypothesis before its results exist. See [Learning from results](#learning-from-results) |
| `strategy` | What each platform ranks on, with the source of every claim, your own numbers for it, one next step per format, and the posts whose reading is due. See [A strategy per platform](#a-strategy-per-platform) |
| `audience` | People to invite and comments to answer that are due today, how often each is checked, and what was sent. See [Invites and replies](#invites-and-replies) |
| `links` | Adds UTM tags, or App Store and Google Play campaign tags, to the links in caption files, after showing the diff |
| `unblock`, `status`, `log` | Lift a block on the owner's word, see where things stand, and read the action log |
| `place` | Proposes a time for each candidate item: by expiry, then priority, then id, into the first free slot that breaks no rule. Lists every item it could not place with the reason. Same input, same output. It never writes the manifest |
| `inventory scan` | Lists files matched by the `inventory` globs in `brand.json` that no manifest uses as a render or caption file, with size, sha256, modification date and, when `ffprobe` is installed, duration. `--also OTHER.json` counts another manifest's files as used. It writes nothing |
| `export csv`, `export ics` | The manifest as CSV (one row per item, captions in full, times with their UTC offset) or as an iCalendar file for the owner's calendar app (one event per item, times in UTC). Prints to standard output, or writes the file given with `--output`, never the manifest, log or `brand.json`. Import is not built: the CSV is for reading and planning in a spreadsheet |
| `calendar`, `report` | One self-contained HTML page each, with no script and nothing loaded from the network. `calendar` shows every week from the first item to the last (or `--from DATE --weeks N`) with each item's state and the days below `min_posts_per_day`. `report --week 2026-W51` (default this week) counts planned, done and open items per platform and lists days below the minimum, items that need attention with the next step, the topic mix and broken variety rules. Both print to standard output or write `--output FILE` |
| `providers` | The providers the agent can post through (browser, manual, Postiz, Buffer, Metricool read-only), with their capabilities and documented rate limits |
| `next --provider`, `record --evidence` | `next --provider NAME` prints the operation to perform through that provider and refuses when it lacks the capability or the login has a restriction, auth or unknown block. `record --evidence FILE` parses a response the agent saved from the provider. The CLI never calls a provider. See [providers](#providers) |
| `evidence` | Parses a saved provider response (create, post list or metrics) and prints what it shows. It writes nothing |
| `record-external` | Records an upload the owner made by hand, with `--uploaded-at` when they know the time. Without a time the upload is not counted, rather than counted at a guessed time |

**Meta pacing rules (defaults):**
- at most 3 uploads per session
- at least 120 s between uploads, plus a random extra after each saved upload when `meta_gap_random_seconds` is set
- at most 10 uploads in any 24 h, rising by 2 after every 7 days with no Meta error record, up to 14; any Meta error sets it back to 10
- at most 7 of those on Facebook and 7 on Instagram
- no uploads between 00:00 and 07:00 manifest time
- at least 60 minutes between sessions
- or, with `meta_uploads_per_hour` set, that many uploads in any 60 minutes, in place of the session size and the break. The daily limit stays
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
| `next_video` | no, unless `require_next_video` is on | YouTube only: the id or link of the video this one leads to. `next` adds the step for it (Related video on a Short, an end screen on a video) and `record` refuses until you pass the saved link with `--next-video-readback`. `false` means it deliberately leads nowhere |
| `topic` | no | What the post is about, such as a product or series. The variety rules count it |
| `expires` | no | Local time after which `next` never issues the item, such as the end of an offer |
| `replaces` | no | Id of the item this one replaces, so its old draft can be listed |

### Logins

Meta counts uploads per login, so the planner does too. Name the login each account posts through:

```json
"accounts": {"main": {"login": "meta-main", "handle": "@example"}}
```

`handle` is optional. When it is set, a reading whose `account_handle` differs is refused, so a reading of the wrong account never counts.

Every manifest that names the same login shares one session, one reservation, one 24 h count and one restriction, wherever its folder is ([example](examples/shared-login/README.md)). A manifest that names none uses `meta-default`, which every such manifest shares. A login is lower case letters, digits, dots, dashes and underscores. All Facebook and Instagram items in one manifest must use one login.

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
| `meta_uploads_per_hour` | off. A whole number, such as `3`, limits uploads in any 60 minutes and replaces the session size and the break between sessions |
| `meta_gap_seconds` | 120 |
| `meta_gap_random_seconds` | 0. `300` adds a random pause of 0 to 300 s to the gap after each saved Meta upload. It only makes the wait longer: the caps, the session break and the quiet hours stay as they are |
| `meta_uploads_per_24h` | 10 |
| `meta_session_break_minutes` | 60 |
| `meta_ramp_step` | 2, added to the 24 h cap per clean period |
| `meta_ramp_days` | 7, the length of a clean period |
| `meta_uploads_ceiling_24h` | 14. Above 14 it needs `meta_ceiling_reason` with the owner's words |
| `meta_uploads_after_error_24h` | off. The daily limit after a Meta error, such as `10`, until `meta_ramp_days` clean days have passed |
| `meta_uploads_per_platform_24h` | 7, for Facebook and for Instagram each |
| `quiet_hours` | `{"start": "00:00", "end": "07:00"}`, or `null` to turn it off |
| `restriction_codes` | `["1390008", "368", "temporarily-blocked"]` |
| `min_posts_per_day` | per platform, off by default |
| `stories_per_week` | `{"min": 1, "max": 2, "platforms": ["instagram", "facebook"]}` |
| `max_consecutive_per_topic` | off. `1` means the same topic never runs twice in a row |
| `max_posts_per_day` | per platform, off by default, such as `{"youtube": 1}` |
| `min_hours_between_posts` | per platform, off by default, such as `{"facebook": 2}`. `validate`, `audit` and `place` report posts planned closer together. Stories and pairs already published do not count |
| `approval` | `"none"`. `"hash"` makes `next` require an approved plan. `validate` warns while it is `"none"`; `"hash"` becomes the default in a later major release |
| `require_next_video` | `false`. `true` makes `validate` fail and `next` refuse a YouTube Short or video without `next_video`. While it is `false`, `validate` warns |
| `link_quota` | off. `{"facebook": 8}` makes `next` refuse a ninth Facebook post with a link in one calendar month, counted across every manifest on the login. Stories with a link do not count. `validate` warns about a month that plans more than the [registry](docs/requirements.md) value either way |
| `max_topic_share` | off. `{"share": 0.6, "days": 14, "min_posts": 4}` caps a topic at 60% of any 14 days that hold at least 4 posts. `days` and `min_posts` default to those values |
| `duration_limits` | per platform and kind, warnings only. See [platform notes](docs/platform-notes.md) |

## Providers

The browser is the default and the only required provider. Postiz and Buffer are optional; Metricool is read-only. The CLI never calls a provider and never holds a token: the agent's host makes the call (an MCP tool or the API), saves the response to a file, and the CLI parses that file. Descriptors live in `skills/social-planner/social_planner/data/providers/`, one JSON file per provider, with capabilities, the status map to item states, an error table and rate limits, each with a source and the date it was read.

```bash
python3 skills/social-planner/planner.py next --item ig1 --provider postiz --apply
```

```bash
python3 skills/social-planner/planner.py record ig1 --evidence create.json --op 3f9c2a1b7d40 --apply
```

```bash
python3 skills/social-planner/planner.py record ig1 --evidence list.json --apply
```

An evidence file wraps the response as returned:

```json
{"provider": "postiz", "call": "create", "via": "api", "read_at": "2026-12-14T10:05:00+01:00",
 "http_status": 201, "response": [{"postId": "post-123", "integration": "integration-456"}]}
```

- Switching provider never lifts a block and never resets a count: every upload is counted on the login, whichever provider made it.
- A create that returns 5xx, or a response the parser does not recognise, is `unknown`. Never call create again for that item.
- A provider's "sent" is not "published": Buffer `sent` in notification mode and Metricool `PUBLISHED` without a public URL leave the item at `submitted`.
- A post the provider holds is not marked gone when the platform does not show it yet.
- Buffer reports 0 for a metric the network did not report. `evidence` prints those as `null` with the reason.
- A provider error on a Facebook or Instagram item is charged to the Meta login like a browser error: a 429 takes a slot, and a 401 or 403 sets an `auth` block that stops the browser path too until the owner runs `unblock --kind auth`.
- An item at `submitted` needs attention in `status` until a provider list or a platform reading settles it, and a scheduled time on the provider that differs from the manifest by a minute or more is a mismatch.

Nothing here was run against a live account. [docs/providers-live-checks.md](docs/providers-live-checks.md) lists the checks to make before trusting each adapter.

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

## Placing new items

`place CANDIDATES.json [--from DATE] [--days N]` proposes times for items that have none yet. The candidates file holds slot times per platform (`"*"` for any other) and items written like manifest items, without `scheduled`, with an optional whole-number `priority` (higher goes first):

```json
{"slots": {"instagram": ["12:00", "19:00"], "*": ["18:00"]},
 "items": [{"id": "tide-8-en-ig", "platform": "instagram", "kind": "reel", "caption": "...", "topic": "tides", "priority": 2}]}
```

- Items go in order of `expires` (soonest first, none last), then `priority`, then `id`. Each takes the first slot from `--from` (default tomorrow) over `--days` (default 14) that passes every check.
- A slot is refused when it is past, at or after the item's `expires`, inside `quiet_hours` (Facebook and Instagram only, as for `next`), already used on that platform and account, over `link_quota` (or the [registry](docs/requirements.md) value when the rule is off, as `validate` counts it), a caption URL past that quota when `brand.json` sets `no-url-after-quota`, over `meta_uploads_per_24h` or `meta_uploads_per_platform_24h` in any 24 h of scheduled times, or when it would break `max_posts_per_day`, `max_consecutive_per_topic` or `max_topic_share`. Live posts from the last `audit --apply` count too.
- The Meta caps are checked against scheduled times with the base `meta_uploads_per_24h`, not the ramp, because the upload time is not known when planning.
- The output lists each placed item as a `+` line ready to add to `items`, the slots it skipped and why, and each item not placed with its reason. Exit code 1 means at least one was not placed. With `--json`, `add` holds the rows to add.

## Brand profile

An optional `brand.json` beside the manifest holds the channel's own house rules. `validate` checks every item against it and reports each problem as a warning, never as an error, so a brand rule never stops an upload. Without the file, nothing changes. See [`examples/brand.json`](examples/brand.json).

| Key | Check |
|---|---|
| `banned_words` | warns when a caption or title uses one of these words, whole words only, case ignored |
| `required_credits` | a list of `{"pattern": "Music:", "when": "render uses music"}`. Warns when a caption lacks the pattern. The CLI cannot tell whether a render uses music, so `when` is only a label for the warning; scope the credit with optional `platforms`, `kinds`, `topics` and `ids` lists (`ids` takes patterns such as `*-music-*`). Without them it applies to every item except Stories |
| `hashtags` | `{"max": 5}` warns above 5 hashtags. `{"required": ["#tides"]}` warns when a caption lacks one |
| `languages` | warns when an item's `language` is not in the list |
| `link_policy` | per platform: `"allow"` (the default), `"no-url"` warns on any URL in a caption, and `"no-url-after-quota"` warns on a URL in a caption once the month's link posts have used the `link_quota` rule or the [registry](docs/requirements.md) value |
| `name`, `voice`, `handles` | notes for the agent and the owner. No check |
| `inventory` | glob patterns for `inventory scan`, such as `renders/**/*.mp4` |

An unreadable `brand.json`, an unknown key or a value of the wrong shape is a warning too.

## Learning from results

The planner ties each number to the manifest item it belongs to, so you can ask which variants did better at the same age. Results live in `metrics.jsonl` beside the manifest, one value per line with its source, the time it was read and the post's age.

```bash
# YouTube Studio: Analytics, Advanced mode, Export, CSV. Say when you downloaded it.
planner.py metrics import "Table data.csv" --source youtube-studio-csv --observed-at 2026-12-20T19:00 --apply
# Business Suite: Insights, Content, Export
planner.py metrics import ig.csv --source business-suite-instagram-csv --observed-at 2026-12-20T19:00 --apply
planner.py metrics report --window 7d --by language
planner.py metrics check --import imp_20261220_1
planner.py metrics suggest
```

- **Equal ages only.** A value counts for a window when it was read within 10 % of 24 h, 7 d or 30 d after the post went live. Nothing is estimated: a post without a reading in the window is listed as not observed.
- **Like with like.** Each table holds one platform, one kind and one metric definition. Instagram views are never added to YouTube views, and `--by platform` is refused.
- **Missing is not zero.** A value the source does not show is stored as `null` with a reason. Columns the planner does not know are kept as `raw:<name>` and never compared.
- **Checks.** `metrics check` lists unmatched posts, values without a publish time and conflicting readings. `metrics check --import ID` reads the source file again and compares a sample of 20 values. `metrics exclude ID --reason` leaves a bad import out of every report.
- **Suggestions.** `metrics suggest` compares languages and topics only when each group has 5 posts or more, names the sample, and says the result is observational. It never changes the manifest.
- **Experiments.** `experiment add FILE` records a hypothesis, its arms and its decision rule, and refuses once any listed post has results in the window. `experiment report ID` says "not enough posts to tell" below `min_per_arm`. See [examples/experiment.json](examples/experiment.json).
- **Source maps.** The CSV column names live in `skills/social-planner/social_planner/data/metrics/sources/` and have not been checked against a real export yet. The import names every mapped column a file lacks and refuses a file with none of the mapped metrics. For any other table, such as one you keep by hand, write a map file and pass its path: `--source my-map.json`.
- **Campaign links.** `links` adds `utm_source`, `utm_medium=social`, `utm_campaign` and `utm_content=<item id>` to web links, `ct` and `mt` to [App Store links](https://developer.apple.com/help/app-store-connect-analytics/acquisition/campaign-links/), and a `referrer` to [Google Play links](https://developer.android.com/games/playgames/user-acquisition). Existing parameters stay. It rewrites caption files only with `--apply`, only for items not uploaded yet, and never a file two items share.

## A strategy per platform

Each platform ranks posts on different things, so the same post rarely suits all of them. `strategy` puts what the platform says beside what your posts did.

```bash
planner.py strategy --platform facebook
planner.py strategy --window 24h
```

- **What counts.** Every signal in [docs/strategy.md](docs/strategy.md) names its source: the platform's own page, code it published, or a study of many accounts. What to do about it is this project's advice. An entry older than 90 days is marked so someone reads the source again.
- **Your numbers.** Each signal shows your median at the chosen age. From 10 posts it also compares your most viewed half with your least viewed half. This shows what happened together, not what caused it.
- **Next.** One step per format: read more results, read a metric nobody has read yet, or run a test. Write the test down with `experiment add` before posting.
- **Readings due.** A 7 d number must be read between 6.3 and 7.7 days after the post goes live. The command lists the posts in that range now and the next ones.
- **TikTok.** The planner does not schedule TikTok posts. `strategy --platform tiktok` shows what TikTok says it ranks on, and an observed metrics file with `"platform": "tiktok"` adds your numbers.

## Invites and replies

Posts bring people who react and comment. `audience` keeps a daily list of what to do with them, using the platforms' own tools.

```bash
planner.py audience
planner.py audience set facebook.invite_reactors --every 2 --max 30 --apply
planner.py audience set x --every off --apply
planner.py audience done facebook.invite_reactors --waiting 12 --sent 9 --approved-by "Sam" --followers 140 --apply
planner.py audience report --days 30
```

| Task | What | Default | Who sends |
|---|---|---|---|
| `facebook.invite_reactors` | Invite people who reacted to a post and do not follow the Page | every day, 50 a day | agent, after approval |
| `facebook.reply_comments` | Answer comments nobody has answered | every day, 20 a day | agent, after approval |
| `instagram.reply_comments` | Answer comments nobody has answered | every day, 20 a day | agent, after approval |
| `youtube.reply_comments` | Answer comments nobody has answered | every day, 20 a day | agent, after approval |
| `x.reply_replies` | Answer replies to your posts | every day, 20 a day | the owner, by hand |

- **How often.** `audience set` takes a task, a platform or `all`. `--every` takes `daily`, `weekly`, `off` or a number of days up to 90, and `--max` sets the most invites or replies a day. The planner never starts itself: a scheduled task in your agent host runs the daily check.
- **Limits.** The daily numbers are this project's own. Meta publishes no number, but it [restricts very frequent engagement](https://transparency.meta.com/policies/community-standards/spam/), manual or automatic. `audience done` warns when the day goes over.
- **X.** X can suspend an account for [scripting its website](https://help.x.com/en/rules-and-policies/x-automation), and an AI reply bot needs its written approval. The agent drafts, and the owner posts.
- **Approval.** `--sent` needs `--approved-by`. The CLI sends nothing itself. The owner can give a standing yes for Facebook invites, so a scheduled run sends them within the daily limit. Replies always need a yes to the exact text.
- **Holds.** `--stopped "message"` records a warning from the platform and holds its tasks until `audience resume` with the owner's words. Facebook and Instagram are held together. A `pause`, or a restriction, unknown or auth block on the Meta login, holds them too.
- **Privacy.** `audience.jsonl` beside the manifest holds settings, counts, the approver's name and any warning text. It never holds the people invited or their comments.

## How the audit matches posts

Platforms never show your manifest ids, and two languages often share a time slot. So the audit matches in this order:
1. the platform id recorded at upload
2. the same minute and the same caption
3. the same minute and a render duration within 0.5 s
4. the only planned post left in that minute

Anything else is reported as ambiguous rather than guessed. Captions are compared after Unicode normalisation, with no-break spaces turned into plain spaces and whitespace runs collapsed. On X, links are masked because X rewrites them.

## Safety rules the agent follows

`SKILL.md` holds the full list for the agent. This is the split between what the code enforces and what it trusts the agent to do.

**Enforced in code** (`next` refuses, or the command needs `--apply`):

- Nothing is written without `--apply`, and the log is append-only.
- One item reserved at a time per Meta login, from any manifest, with a lock so two agents cannot both be handed one.
- Meta pacing: 3 uploads per session, 120 s apart (plus the random pause when it is set), 60 minutes between sessions, a 24 h cap from 10 to 14, 7 per platform, and no upload between 00:00 and 07:00.
- A restriction, an unknown error or an auth error blocks the login for every manifest until `unblock` with the owner's words. A caption mismatch blocks until a matching readback.
- An item already uploaded, or whose outcome is unknown, is never handed out again without `reconcile` or the owner's `retry`.
- With `rules.approval: "hash"`, only the plan the owner approved, unchanged, is issued. `pause` stops every manifest. An expired item is never issued. With `link_quota`, a linked post past the monthly quota is refused.

**Trusted to the agent** (the code cannot see the platform):

- Reading back the caption the platform saved, in full, and passing it to `record` as read.
- Never uploading outside `next`, and never using one composer for Facebook and Instagram.
- Never sending an invite or a reply the owner did not approve, never following anyone from the owner's account, and never scripting X.
- Never deleting a draft without the owner's yes, and never switching account or provider to get past a block.

## Learn from each other

[docs/platform-notes.md](docs/platform-notes.md) collects what is known about each platform's limits, with a source for every line. If you hit a new limit, error code or quirk, open a "Platform lesson" issue. [CONTRIBUTING.md](CONTRIBUTING.md) explains how lessons become defaults.

## Prior art

- [Postiz](https://github.com/gitroomhq/postiz-app) (AGPL-3.0) is a full self-hosted scheduler with an API, MCP server and agent skill.
- [Mixpost](https://github.com/inovector/mixpost) (MIT) is a self-hosted Laravel scheduler that keeps a caption version per account.
- [Buffer](https://buffer.com/pricing) has a free tier: 3 channels and 10 queued posts each.

This project does not compete with any of them. It audits and paces the scheduling you already do by hand or through an agent, with no server, no account and no API keys. Buffer integration is a possible later phase.

## Versions

Releases follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html). [CHANGELOG.md](CHANGELOG.md) lists each release with its migration steps, and [docs/compatibility.md](docs/compatibility.md) states what a release keeps compatible and which systems are tested.

## Development

```bash
python3 -m unittest
```

The `ffprobe` test generates a 1 s clip and runs only when `ffmpeg` and `ffprobe` are installed.

## License

[MIT](LICENSE)
