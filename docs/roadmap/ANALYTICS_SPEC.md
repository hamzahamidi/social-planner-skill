# Local-first analytics

How social-planner should learn from results without a hosted service, an SDK or a score it cannot justify. Built in M7: see [Learning from results](../../README.md#learning-from-results) for the commands.

**Scope in one sentence.** Import metrics the owner already has (dashboards, CSV exports, provider APIs), store them raw with their source and age, compare posts only at equal ages and only on metrics that mean the same thing, and answer the owner's questions with counts and ranges, never with a virality score or a causal claim.

## Why this is worth building, and why small

The owner already reads results per topic before agreeing a mix (`SKILL.md`, "Agree on the mix first"), and does it by hand each time. A video channel posts the same story as a long video, Shorts, Reels and X posts in two languages; a game studio sends players to store pages. Both need to know which variants earn attention.

Neither needs a dashboard product: Metricool, Buffer and Postiz all ship one. What none of them does is tie results to the **plan**: the manifest item, its group, language, topic, campaign and the experiment it belonged to. That join is the planner's job.

## Data model

One append-only file per project: `metrics.jsonl` beside the manifest. One line per observation.

```json
{"item": "tide-5-es-ig", "platform": "instagram", "platform_id": "1000000000000002",
 "metric": "views", "value": 4210, "unit": "count",
 "observed_at": "2026-12-20T19:05:00+01:00", "published_at": "2026-12-19T19:00:00+01:00",
 "age_h": 24.1, "source": "business-suite-insights", "source_file": "observed/metrics-ig-1220.csv",
 "definition": "instagram.views.2025", "import": "imp_20261220_1"}
```

| Field | Rule |
|---|---|
| `item` | Manifest id when matched, else `null` with `platform_id` kept |
| `metric` | Name from the metric dictionary below. Unknown names are kept under `raw:<name>` and never compared |
| `observed_at`, `published_at`, `age_h` | Required. Without `published_at` the row is stored but cannot enter equal-age comparisons |
| `source` | Where the number came from: dashboard name, provider, API, manual |
| `definition` | Versioned metric definition. Platforms rename and redefine metrics over time; two definitions are never compared. The definition id changes whenever a platform's help page for that metric changes |
| `import` | Import batch id, so a bad import can be excluded as a whole |

Missing data is explicit: a row with `"value": null, "reason": "not shown for Stories after 24 h"` is better than no row, because "no row" is ambiguous between "zero" and "unknown".

## Sources

| Source | How | Effort | Notes |
|---|---|---|---|
| Manual entry | `metrics add ITEM --metric views --value 4210 --at ...` | XS | Always available |
| Platform CSV exports | `metrics import FILE --source youtube-studio-csv` with a column map per source | S | YouTube Studio and Meta Business Suite both export tables; maps live in `metrics/sources/*.json` |
| Dashboard read by the agent | Agent writes an observed metrics file, as with posts | S | Same freshness and account rules as other readings |
| Buffer MCP | Agent calls `get_aggregated_post_metrics` or `list_posts` with metrics and saves the response | S | Buffer notes metrics refresh daily and can take about 24 h to appear; unreported metrics come back as 0, which the importer must turn into `null` |
| Metricool MCP | `get_metrics`, per-network post tools | S | Free plan keeps 30 days of analytics |
| Postiz | `postAnalyticsTool`, API | S | Ranges of 7, 30 or 90 days by platform |
| Official APIs | Extension only | M | YouTube Analytics API, Instagram insights |

## Equal-age comparison

A post seen at 3 days has had more time than one seen at 6 hours. Comparing them is the most common analytics mistake in small channels.

- **Windows.** 24 h, 7 d and 30 d after `published_at`. An observation counts for a window if `age_h` is within ±10% of it (21.6 to 26.4 h for 24 h).
- **No interpolation.** If no observation falls in the window, the cell is "not observed", not estimated.
- **Report shape.** One table per window; posts without an observation in that window are listed as missing, with the count.

## What is compared with what

| Allowed | Not allowed |
|---|---|
| Two Instagram Reels at 7 d, same metric definition | Instagram "views" against YouTube "views": different counting rules |
| Two language variants on one platform | A Story against a Reel |
| A topic's median against another topic's median, same platform and kind | Facebook reach against Instagram reach as if one audience |
| A post against the account's own median for that kind | A post against another account |

Cross-platform questions get a per-platform answer side by side, never a single merged number.

## Metric dictionary (starting set)

| Metric | Platforms | Definition note |
|---|---|---|
| `views` | YouTube, Instagram, Facebook, X | Platform-defined; versioned per platform |
| `avg_view_duration_s` | YouTube, Instagram Reels | Where shown |
| `retention_pct_at_3s`, `retention_curve` | YouTube | Retention analysis for documentaries |
| `likes`, `comments`, `shares`, `saves` | all, where shown | Counts |
| `follows_from_post` | Instagram, YouTube (subscribers gained) | Where shown |
| `link_clicks` | Facebook, X, Stories with link stickers | From the platform or from the owner's own redirect logs |
| `store_visits`, `installs` | App Store Connect, Play Console, itch.io | Imported from store consoles by campaign, never from an SDK |

## Attribution without SDKs

- **UTM tags.** `link` on an item gets `utm_source`, `utm_medium=social`, `utm_campaign` and `utm_content=<item id>` added by `links --apply` (shows the diff first, rewrites caption files of items not uploaded yet). Store consoles and site analytics then report by campaign.
- **Store campaign links.** App Store and Google Play both accept campaign parameters on store links that their consoles report (App Store `ct`, `pt` and `mt` per [App Store Connect help](https://developer.apple.com/help/app-store-connect-analytics/acquisition/campaign-links/); Google Play `referrer`, URL encoded and 512 characters at most, per [Android docs](https://developer.android.com/games/playgames/user-acquisition)). The item id is the campaign content.
- **Limits stated.** X charges an API post with a URL more than one without ([X pricing](https://docs.x.com/x-api/getting-started/pricing)), and the Facebook Page in the field hit a limit of 8 link posts a month. Link placement is a constraint the calendar placement must respect, not a free choice.

## Experiments

A light framework that makes the owner write the hypothesis before the result exists.

```json
{"id": "exp-hook-question", "created": "2026-12-20",
 "hypothesis": "Reels that open with a question get more 7 d views than ones that open with a number",
 "metric": "views", "window": "7d", "platform": "instagram", "kind": "reel",
 "arms": {"question": ["e3s1-fr-ig", "e3s3-fr-ig"], "number": ["e3s2-fr-ig", "e3s4-fr-ig"]},
 "min_per_arm": 5, "decision_rule": "adopt if every question post beats the number median"}
```

- **Recorded first.** `experiment add` refuses if any listed item already has metrics in the window.
- **Small samples said plainly.** With fewer than `min_per_arm` posts per arm the report says "not enough posts to tell" and shows the raw values. Above it, it shows medians, ranges and the share of pairs where one arm won, and still says "observational: other things changed too".
- **No p-values by default.** A channel posting 10 Reels a week will not reach a sample where a test is meaningful in a reasonable time, and a p-value would look more certain than it is.
- **Never causal.** Wording is fixed: "posts in arm A had higher median views at 7 d (n = 6 and 5)". Never "A causes" or "A performs better".

## Recommendations

The planner may suggest, never decide. Each suggestion names its evidence and its sample.

- "Spanish Shorts on YouTube had a 7 d median of 1,240 views over 9 posts; English had 380 over 7. Consider more Spanish slots." with both lists linked.
- "No 7 d observation for 12 of 31 posts this month. Read Insights for those before comparing."
- Suggestions never touch the manifest. The owner agrees the mix (existing rule).

## What not to build

| Not building | Why |
|---|---|
| Virality or quality scores | No ground truth; a number would be trusted more than it deserves |
| Cross-platform totals | Metrics are defined differently per platform |
| Best time to post | Metricool and Buffer offer it; small channels lack data to compute it honestly |
| Competitor tracking | Needs scraping or paid APIs; ToS risk |
| A dashboard web app | Plain tables and an optional static HTML report are enough |

## Commands

```
metrics import FILE --source NAME [--observed-at TIME] [--apply]
metrics add ITEM --metric NAME --value N --at TIME [--apply]
metrics report [--window 24h|7d|30d] [--by topic|language|group|kind] [--platform P] [--metric M]
metrics check [--import ID] [--sample 20]
metrics suggest [--window W] [--metric M] [--min 5]
metrics exclude ID --reason TEXT [--apply]
experiment add FILE [--apply]
experiment report ID
links [--campaign NAME] [--apply]
```

All read-only unless `--apply`, like every other command. Experiments live in `experiments.jsonl` beside the manifest.
