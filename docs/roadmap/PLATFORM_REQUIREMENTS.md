# Platform requirements registry

A proposed versioned registry of every platform limit social-planner checks, with where each number comes from and how sure it is. Today these numbers live in [`model.py`](../../skills/social-planner/social_planner/model.py) defaults and in [`docs/platform-notes.md`](../../docs/platform-notes.md). This document proposes the format and the first entries; it does not change `platform-notes.md`, which [PR #3](https://github.com/hamzahamidi/social-planner-skill/pull/3) is editing.

## Why a registry

A limit without a source cannot be checked when the platform changes it, and a limit without a label reads as more certain than it is. Meta's own page gives the Instagram API publishing limit as both 100 and 50 in 24 hours; the planner's Meta cap of 10 a day is a field-derived policy, not a Meta number. Those are different kinds of fact and must look different.

## Labels

| Label | Means | Can block |
|---|---|---|
| `official` | Stated on the platform's own documentation | yes |
| `provider` | Stated by a provider (Buffer, Postiz, Metricool) for its own path | yes, for that provider only |
| `observed` | Seen in the field, with date and count | as a warning, or as policy if the owner adopts it |
| `policy` | The owner's or the project's own safety choice | yes |
| `unverified` | Commonly quoted, no primary source found | warning only |

## Entry format

One JSON file per platform under `skills/social-planner/requirements/`. Each entry:

```json
{
  "id": "instagram.reel.duration_max",
  "platform": "instagram", "kind": "reel", "path": "api",
  "rule": "duration_s <= 900",
  "value": 900, "unit": "s",
  "label": "official",
  "source": "https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media",
  "verified": "2026-12-19",
  "conditions": "Reels published through the Instagram Graph API",
  "severity": "error",
  "configurable": false,
  "note": "The Business Suite composer may differ; not checked"
}
```

| Field | Rule |
|---|---|
| `path` | `api`, `web` (Business Suite, Studio, x.com), `app`, or a provider id. A limit for one path never applies to another without its own entry |
| `severity` | `error` blocks `next`; `warning` is reported; owners can lower an `error` only for `policy` entries |
| `configurable` | Whether `rules` may override it. `official` limits are not configurable upward |
| `verified` | Date a person or agent last read the source. `validate` warns when it is over 180 days old |

## First entries

All read on 19 December 2026 unless marked otherwise.

### Instagram

| Id | Value | Label | Source |
|---|---|---|---|
| `instagram.caption.length_max` | 2,200 characters | official | [IG media reference](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media) |
| `instagram.caption.hashtags_max` | 30 | official | same |
| `instagram.caption.mentions_max` | 20 | official | same |
| `instagram.reel.duration` | 3 s to 15 min (API path) | official | same |
| `instagram.reel.size_max` | 300 MB | official | same |
| `instagram.reel.container` | MOV or MP4, moov atom at front, no edit lists | official | same |
| `instagram.reel.video` | H.264 or HEVC, progressive, closed GOP, 4:2:0, 23 to 60 fps, max 1920 px wide | official | same |
| `instagram.reel.aspect` | 0.01:1 to 10:1, 9:16 recommended | official | same |
| `instagram.reel.audio` | AAC, max 48 kHz, mono or stereo, 128 kbps | official | same |
| `instagram.reel.cover` | JPEG, max 8 MB | official | same |
| `instagram.image` | JPEG, max 8 MB, aspect 4:5 to 1.91:1, width 320 to 1440 px | official | same |
| `instagram.api.publishing_24h` | "currently 50"; read `content_publishing_limit` live | official, inconsistent | [content_publishing_limit](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/content_publishing_limit); [publishing guide](https://developers.facebook.com/docs/instagram-platform/content-publishing) also says 100 |
| `instagram.api.containers_24h` | 400 | official | IG media reference |
| `instagram.story.link_sticker_api` | not available through the API | official | [platform notes](../../docs/platform-notes.md) |
| `instagram.reel.recommend_max` | 180 s for recommendation to new audiences | unverified | platform notes (secondary sources) |
| `instagram.story.clip_max` | 60 s per clip | unverified | platform notes (secondary sources) |

### Facebook

| Id | Value | Label | Source |
|---|---|---|---|
| `facebook.reel.duration_api` | 3 to 90 s; 60 s when also published as a Page story | official | [Reels publishing](https://developers.facebook.com/docs/video-api/guides/reels-publishing) |
| `facebook.reel.video_api` | MP4 recommended, 9:16, min 540x960, 24 to 60 fps, H.264 or H.265, closed GOP 2 to 5 s | official | same |
| `facebook.reel.audio_api` | AAC LC stereo 48 kHz, 128 kbps or more | official | same |
| `facebook.reel.api_24h` | 30 per Page | official | same |
| `facebook.link_posts_month` | 8 a month on one Page through Business Suite | observed (1 Page, Dec 2026) | field report, 15 Dec 2026 |
| `facebook.story.clip_max` | 120 s | unverified | platform notes (secondary source) |

### Meta, both platforms, web path

| Id | Value | Label | Source |
|---|---|---|---|
| `meta.web.restriction_volume` | Error 1390008 after about 20 Reel uploads in one day from one login | observed (1 login, Dec 2026) | field report |
| `meta.web.uploads_session` | 3 | policy | `model.py` default |
| `meta.web.gap_s` | 120 | policy | same |
| `meta.web.uploads_24h` | 10, ramp to 14 under the volume rules | policy | same; volume spec |
| `meta.web.session_break_min` | 60 | policy | same |
| `meta.web.one_platform_per_composer` | one upload per platform | observed and policy | field report |
| `meta.error.368` | temporary block for policy violations | official | [Graph API error handling](https://developers.facebook.com/docs/graph-api/guides/error-handling) |

### YouTube

| Id | Value | Label | Source |
|---|---|---|---|
| `youtube.short.duration_max` | 3 min, square or vertical | official | [YouTube Help](https://support.google.com/youtube/answer/15424877) |
| `youtube.title.length_max` | 100 characters, no `<` or `>` | official | [videos resource](https://developers.google.com/youtube/v3/docs/videos) |
| `youtube.description.length_max` | 5,000 characters, no `<` or `>` | official | same |
| `youtube.tags.total_max` | 500 characters | official | same |
| `youtube.api.uploads_day` | 100 `videos.insert` calls a day, 1 unit each (raw page text checked) | official | [quota costs](https://developers.google.com/youtube/v3/determine_quota_cost) |
| `youtube.api.units_day` | 10,000 units for other endpoints; `videos.update` 50 | official | same |

### X

| Id | Value | Label | Source |
|---|---|---|---|
| `x.post.length_max` | 280 weighted characters; URLs count 23, emoji 2, CJK 2 | official | [counting characters](https://docs.x.com/fundamentals/counting-characters) |
| `x.video.duration` | 0.5 s to 20 min, 512 MB (longer for Premium) | official | [media best practices](https://docs.x.com/x-api/media/quickstart/best-practices) |
| `x.video.format` | H.264 High, AAC LC, max 60 fps, aspect 1:3 to 3:1 | official | same |
| `x.image` | JPG, PNG, GIF, WEBP, 5 MB | official | same |
| `x.api.posts_15min` | 100 per user | official | [rate limits](https://docs.x.com/x-api/fundamentals/rate-limits) |
| `x.api.cost_post` | $0.015, or $0.200 with a URL (raw page text checked) | official | [pricing](https://docs.x.com/x-api/getting-started/pricing) |
| `x.web.video_max_free` | 140 s without Premium | official | [X Help](https://help.x.com/en/using-x/premium-longer-videos) (platform notes) |

### Providers

| Id | Value | Label | Source |
|---|---|---|---|
| `buffer.api.free_15min` | 150 requests | provider | [Buffer limits](https://developers.buffer.com/guides/api-limits.html) |
| `buffer.api.free_24h` | 600 requests | provider | same |
| `buffer.free.queued_per_channel` | 10 | provider | [Buffer pricing](https://buffer.com/pricing) |
| `postiz.api.creates_hour` | 90 | provider | [Postiz limits](https://docs.postiz.com/cloud/limits.md) |
| `metricool.free.posts_month` | 20 | provider | [Metricool pricing](https://metricool.com/pricing/) |

## How entries change

- A pull request that changes a value updates `verified` and `source` in the same commit.
- A field report adds an `observed` entry with the date, the number of accounts and the count, through the [platform lesson](../../.github/ISSUE_TEMPLATE/platform-lesson.md) template.
- An `observed` entry becomes `policy` only by the owner's decision, recorded in the commit body.
- `docs/platform-notes.md` stays the human narrative. A generated table from the registry replaces its numeric rows once PR #3 has merged.
