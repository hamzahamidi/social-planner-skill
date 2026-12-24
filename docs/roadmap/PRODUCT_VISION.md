# Product vision

What social-planner should become, who it is for, and what it should refuse to become. Proposed for the owner's review.

## Positioning

**social-planner is the safety and verification layer between an AI agent and a creator's social accounts.** The plan lives in files the creator owns. A gate decides what the agent may do next and refuses when it should stop. Nothing counts as done until the platform shows it back.

It is not a scheduler. Buffer, Metricool, Postiz, Mixpost and Postbase schedule well and ship MCP servers, and Buffer and Metricool have free plans ([market analysis](MARKET_ANALYSIS.md)). It is the part none of them documents: a local, deterministic record of what was planned, approved, attempted, verified and learned, which works with the browser the creator already uses or with any of those services underneath.

"Social media as code" here means what infrastructure as code means: a declarative plan in version control, a `plan` and `diff` before anything changes, an approval, an apply that refuses on drift, and a state that can be reconciled with reality.

### Claims the evidence supports

- Free, MIT, standard-library Python, no account, no server.
- Works in Claude Code and in any Agent Skills host, with or without MCP.
- Caption readback: every upload is checked against what the platform saved. The field run of December 2026 caught captions flattened by Meta's list view and links refused by the Facebook link limit.
- Pacing that reflects a real Meta restriction (error 1390008 after about 20 uploads in a day, one field report).

### Claims to avoid until there is evidence

| Claim | Why not yet |
|---|---|
| "Prevents Meta restrictions" | One field report. Say "paces uploads below the volume that preceded a restriction in the field" |
| "Never posts twice" | Not true today (A1, A5, A6, A12b in the [audit](REPOSITORY_AUDIT.md)), and exactly-once is impossible through a browser. After the fixes: "never issues an item twice without a reconcile and the owner's retry" |
| "Works with every platform" | Four platforms, two of them through Meta Business Suite |
| "Better than Buffer or Metricool" | Different job. Say what it adds on top |
| "Safe for agents" | Say which rules are enforced in code, and link the list |

## Who it is for

| User | Job | Why social-planner |
|---|---|---|
| Solo creator with an agent | "Post this week's 20 Shorts and Reels without getting blocked or posting the wrong caption" | Gate, pacing, readback, audit of gaps |
| Indie developer | "Announce a release on four networks in three languages and see which sent players to the store" | Variants by group and language, UTM per item, store console import |
| Small business | "Keep a steady calendar across two products without one crowding out the other" | Topic mix rules (exist), calendar placement, expiry |
| AI content pipeline | "Render, caption, plan and post from a repository, with a human approving the batch" | Manifest in the repo, `plan`, `diff`, `approve`, JSON output |

**Not for:** agencies managing dozens of clients, a full social inbox, paid ads, bought followers or engagement, mass-invite extensions and automatic replies. `audience` covers only a short list of owner-approved invites and replies through the platforms' own tools.

## Validation against real workflows

Two typical user profiles shaped the design. The risk is overfitting to them, so each need is checked against the other user types.

### A bilingual video channel

A channel publishing in two languages. Long videos on YouTube; Shorts, Reels and posts cut from them on YouTube, Facebook, Instagram and X.

| Need seen in the field | Covered today | Roadmap | Generalises to |
|---|---|---|---|
| About 85 items a month across 4 platforms and 2 languages | yes | | any multi-platform creator |
| Facebook and Instagram as two uploads, never one composer | yes (rule) | enforced per provider | anyone on Business Suite |
| Facebook link limit of 8 a month | no (owner decided by hand) | `link_quota` rule per account, counted in the ledger | any Page |
| Weekly plan targets of about 43 Meta uploads | no | `weekly` from `feat/volume-ramp`, after the safety fixes | any Meta Page |
| Stories with link stickers by hand | yes (report) | | anyone |
| Wrong ids recorded from thumbnails | no | audit cross-check of recorded ids (A11, SP-26); a format check alone would not catch numeric file names | any browser workflow |
| Retention by language and topic | no | [analytics](ANALYTICS_SPEC.md) equal-age reports | any creator |
| Music credit in every description | no | brand profile `required_credits` check | anyone using licensed music |

### An indie game studio

A small studio with several games, multilingual campaigns, store links, free tiers only, no SDKs.

| Need | Covered today | Roadmap | Generalises to |
|---|---|---|---|
| Several products on one account without one crowding the rest | yes (`max_topic_share`, `max_consecutive_per_topic`) | calendar placement explains conflicts | small businesses |
| Same announcement in several languages | partly (`group`, `language`) | variant checks: every language present, captions differ | indie devs |
| Store traffic per post without an SDK | no | UTM and store campaign parameters per item; console import | indie devs, small businesses |
| Release-day posts that must not go out late | no | `expires` | product launches |
| Free tiers only | yes | stays a constraint on every provider | everyone |

## Content management

### Brand profiles

`brand.json` beside the manifest, optional. Checks produce warnings, never blocks, unless the owner moves a check into `rules`.

```json
{"name": "Example channel", "languages": ["fr", "en"],
 "required_credits": [{"when": "render uses music", "pattern": "Music:"}],
 "banned_words": ["guaranteed"], "hashtags": {"max": 5},
 "link_policy": {"facebook": "no-url-after-quota"},
 "handles": {"instagram": "@example", "x": "@example"}}
```

### Content inventory from local repositories

`inventory scan` lists candidate assets the owner already has, by glob patterns declared in `brand.json` (`renders/**/*.mp4`, `captions/*.txt`), and reports which are not in any manifest. It is deterministic: file names, hashes, durations, dates. It never writes a manifest; it prints rows the agent can propose.

### Calendar placement

A deterministic scheduler that places items into slots and explains every conflict. It replaces "fill the empty days with whatever is left", which `SKILL.md` already forbids in prose.

- **Inputs.** Candidate items with topic, product, language, platform, kind, expiry; reserved slots; existing live posts from the last audit; rules (frequency per platform, `max_posts_per_day`, `max_consecutive_per_topic`, `max_topic_share`, quiet hours, link quota, Meta caps).
- **Method.** Greedy by expiry then priority, with a fixed tie-break on item id, so the same inputs always give the same calendar. No solver dependency.
- **Output.** A proposed manifest diff, plus every rule that stopped a placement: "`guess-l12-fr-ig` not placed on 22 Dec: Instagram already has 2 posts that day (max 2). Next free slot: 23 Dec 19:00."
- **Never applied by itself.** The owner approves the diff.

### Quality checks (warnings)

Caption length against the requirements registry, hashtag count, link present when `link` is set, caption language against `language` (a stopword heuristic, no model), duplicate captions within one platform, missing music credit, banned words.

## Advanced options, evaluated

Each option was weighed on value, precedent, feasibility, data, privacy, platform limits, dependencies, maintenance and effort. **Core** ships in the main package; **extension** is a separate optional folder or a documented recipe.

| Option | Value | Precedent | Effort | Maintenance | Verdict |
|---|---|---|---|---|---|
| Local HTML calendar | High: the month, gaps and blocks at a glance | every scheduler has one | S (static file from manifest and log) | low | **Core**, later milestone |
| Weekly report | High: one page of gaps, failures, verified counts and metrics | Buffer's `review_weekly_posts` MCP prompt | S | low | **Core** (`report --week`) |
| CSV export and import | Medium: spreadsheets are how small teams plan | Buffer, Metricool, Publer | S | low | **Core** |
| iCalendar export | Medium: the plan in the owner's calendar | common | XS | low | **Core**, read-only `.ics` |
| Two-way calendar sync | Low: a second source of truth | | M | high | **Reject** |
| Repurposing long video into Shorts | High for video channels | OpusClip, Postiz clipping | L | high, model-dependent | **Reject in core**; `group` already ties cuts together |
| Evergreen recycling | Medium | Publer recycling | S | low | **Extension**: `plan --reuse` proposes old items past a cool-down; owner approves |
| Remotion and FFmpeg recipes | Medium | | S (docs) | low | **Extension**: documented recipes, no code dependency |
| Accessibility audit | Medium: alt text on images, burned-in captions on video | platform alt-text fields | S | low | **Core** warning: `alt_text` required on image posts when `rules.require_alt_text` |
| Community rules (subreddits, groups) | Low for current users | | M | high, rules change often | **Reject** |
| Competitor benchmarking | Low | Metricool competitors | M | high, scraping risk | **Reject** |
| Trends, social listening | Low | Hootsuite listening MCP | L | high; needs paid APIs or scraping | **Reject** |
| Unified inbox | Low for this tool's job | Buffer, Hootsuite | L | high | **Reject** |
| Public MCP server for social-planner | Medium: chat hosts without a shell could use it | Buffer, Postiz, Metricool, Mixpost all ship one | M | medium: a second interface to keep in step | **Later extension**, after the CLI's JSON contract is stable; stdio only, same gate, no network |
| Repository integration | Medium for teams | | XS (a sample workflow) | low | **Extension**: example GitHub Actions file that runs `validate --no-probe` on a pull request |

## Non-goals

- Logging in, holding tokens, or automating platform UIs from the CLI.
- Any feature that helps get around a platform's limits, restrictions or terms.
- A hosted service, an account system, or a paid tier of the core.
- AI-generated content or scores as a dependency. Optional local models may add notes, never decisions.
- Becoming a general social media suite.
