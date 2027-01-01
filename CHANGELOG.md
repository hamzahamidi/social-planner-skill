# Changelog

Every release follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html) against the contract in [docs/compatibility.md](docs/compatibility.md). Each release's assets and checksums are on its [GitHub release](https://github.com/hamzahamidi/social-planner-skill/releases).

## 0.12.0 (2027-01-01)

Adds an hourly limit for Meta uploads and a minimum gap between posts.

- `rules.meta_uploads_per_hour` limits uploads in any 60 minutes. When it is set, it replaces the session size and the break between sessions. The daily limit, the gap between uploads, quiet hours and every block stay as they are.
- `rules.meta_uploads_after_error_24h` lowers the daily limit after a Meta error until `meta_ramp_days` clean days have passed.
- `rules.min_hours_between_posts` reports posts on one account planned closer together than the given hours. Stories and pairs already published do not count.
- `status`, `plan` and `weekly` show and follow the hourly limit.
- All three are off by default. Older planners refuse a manifest that has them, so update every installed copy first.

## 0.11.0 (2026-12-29)

Adds a random pause after each saved Meta upload.

- `rules.meta_gap_random_seconds` adds a random extra, from 0 to that many seconds, to `meta_gap_seconds` after each saved upload. It is 0 by default, so nothing changes until the owner sets it. `next`, `status` and `weekly` use the same pause, and asking again does not change it. An upload that ended in an error waits for the plain gap.
- `plan` prints the random pause, and its `--json` rules hold `meta_gap_random_seconds`. An approved plan stays approved when the rule changes.
- The skill asks the agent to pause between YouTube uploads as well.
- Older planners refuse a manifest that has the new rule, so update every installed copy first.

## 0.10.0 (2026-12-24)

Reports what differs from the plan more exactly.

- `audit` and `diff` list posts whose time differs from the plan, matched by their platform id. A scheduled post must match to the minute; a published one has 15 minutes. A post moved to a day outside its planned range is found too.
- With `rules.approval: "hash"`, changing the `link` or `expires` of an approved item needs a new approval. `plan` prints the link. **Migration:** items that have a link or an expiry need approving once more after the update; the others keep their approval.
- `diff` lists a caption it could not read in full under `unreadable`, no longer under `changed`.
- `audit` and `diff` exit 1 when a post has moved.
- `strategy` has four more YouTube entries, each from a YouTube help page: the usual click-through range, how a title and thumbnail test picks its winner, what Home and suggested videos rely on, and how rarely viewers move between Shorts and long videos.

## 0.9.0 (2026-12-24)

Keeps the audience check to invites and replies.

- `facebook.follow_back` is removed. The check invites people to follow the owner and never follows anyone from the owner's account. Settings and counts already stored for that task are ignored; nothing needs migrating.
- The owner can approve Facebook invites once for every day, so a scheduled run sends them within the daily limit. Replies still need a yes to the exact text.

## 0.8.0 (2026-12-24)

Adds a daily check for people to invite and comments to answer.

- `audience` lists the invites and replies due today on Facebook, Instagram, YouTube and X, with where to find them, who sends them and how many are left for the day. `audience set` changes how often each task is due and its daily limit. `audience done` records counts, `audience report` adds them up beside the follower count, and `audience resume` lifts a hold after a platform warning.
- Invites and replies need the owner's approval. On X the owner posts them, because X can suspend accounts for scripting its website.
- The product vision allows owner-approved invites and replies through the platforms' own tools.

## 0.7.0 (2026-12-23)

Shows what each platform ranks on, how your own posts do on it, and what to test next.

- `strategy` is a read-only command. For YouTube, Instagram, Facebook, X and TikTok it lists the signals the platform ranks on, each with its source and the date it was read. Beside each signal it prints your own median, and from 10 posts it compares the most and least viewed halves. It names one next step per format and the posts whose reading is due. The registry is in [docs/strategy.md](docs/strategy.md).
- New metrics: `stayed_to_watch_pct`, `avg_pct_viewed` and `thumbnail_ctr_pct` for YouTube, and `avg_view_duration_s` for Facebook. The YouTube Studio and Business Suite source maps read them.
- `metrics import` no longer reports a column as missing when the file has another column for the same metric.
- The skill asks the agent to agree a strategy per platform with the owner before it fills a calendar.

## 0.6.0 (2026-12-23)

Makes sure a YouTube viewer who reaches the end has a next video to click.

- YouTube items take `next_video`, the video a Short or video leads to. `next` prints the step to set it, and `record` needs it read back with `--next-video-readback`. The opt-in rule `require_next_video` makes it mandatory; without the rule, `validate` warns.
- `rules.approval` keeps its default of `"none"`. The README and the `validate` warning now say, like the compatibility contract, that `"hash"` becomes the default in a major release.
- `AGENTS.md` tells agents working on this repository never to publish private information.

## 0.5.0 (2026-12-19)

Adds analytics, providers, calendar tools and release tooling. This repository's history starts at 0.5.0; the entries below it describe earlier versions, which have no release here.

- `metrics import`, `metrics report`, `metrics check` and `metrics suggest` store results in `metrics.jsonl` beside the manifest and compare posts only at equal ages (24 h, 7 d, 30 d) and on one metric definition at a time. `experiment` records a hypothesis before results, and `links` adds campaign parameters to web and store links.
- `providers`, `next --provider`, `record --evidence`, `evidence` and `record-external` let an agent post through the browser, by hand, Postiz or Buffer under the same gate, and record hand uploads. A hand upload without `--uploaded-at` is recorded but not counted toward the 24 h Meta cap.
- `brand.json` warnings, `place` for proposing times, `inventory scan`, `export csv`, `export ics`, and self-contained HTML `calendar` and `report` pages.
- `CHANGELOG.md`, the compatibility contract, a release check that compares the tag with every version in the repository, issue templates for bugs and provider requests, a root `plugin.json` for Agent Plugins hosts, and an example of two manifests on one login.

## 0.4.0 (2026-12-19)

Shares Meta pacing per login, tracks one state per post, raises the Meta cap only after a clean record, checks renders against a sourced requirements registry, and adds plan, diff and approve.

- Facebook and Instagram pacing lives in one ledger per login under `$SOCIAL_PLANNER_HOME`, shared by every manifest on that login, with a lock so two agents cannot write at once.
- Each item has one lifecycle state, and an item already uploaded is never handed out again. `reconcile` and `retry` handle unknown outcomes.
- The Meta cap starts at 10 per 24 hours and rises by 2 after 7 clean days with uploads, up to 14. Each platform is capped at 7 per 24 hours, and no Meta upload runs between 00:00 and 07:00. `weekly` reports which Weekly plan targets fit.
- `validate` checks renders and text against a requirements registry, and `requirements` prints it. Opt-in `link_quota` counts posts with a link per login and month.
- `plan`, `diff` and `approve` record the owner's approval of an exact plan. `pause`, `resume` and `commands` are new.

### Migration

Upgrade every installed copy before the next Meta upload: an older copy does not read the ledger. Then, between sessions, run once per manifest:

```bash
python3 skills/social-planner/planner.py --manifest manifest.json doctor --migrate --apply
```

Until a log is migrated, read commands warn and writing commands refuse. A manifest with `meta_uploads_per_24h` above 14 stops loading until it sets `meta_uploads_ceiling_24h` and `meta_ceiling_reason`.

## 0.3.0 (2026-12-16)

Flags calendars that repeat one topic.

- Items take an optional `topic`. Opt-in rules `max_consecutive_per_topic`, `max_posts_per_day` and `max_topic_share` fail `validate` and `audit` when broken.
- `audit` counts live posts outside the manifest by their `topic` label. `next` warns when the item it issues breaks a rule. `mix` prints posts per topic per week.

### Migration

None. Manifests without topics or these rules work as before.

## 0.2.0 (2026-12-14)

- `next --item ID` issues the named item instead of the earliest pending one, under the same rules and blocks.

### Migration

None.

## 0.1.1 (2026-12-14)

- Adds the plugin icon. The skill and the CLI behave as in 0.1.0.

## 0.1.0 (2026-12-13)

First release: `validate`, `audit`, `drafts`, `stories`, and the `session`, `next` and `record` upload gate with Meta pacing, restriction blocks and caption readback.
