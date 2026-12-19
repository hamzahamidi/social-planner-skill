# Provider integrations

How social-planner works with the tools people already use to post, without holding their credentials and without letting any of them bypass the shared safety policy. Sources for every vendor fact are in [REFERENCES.md](REFERENCES.md); all were read on 19 December 2026.

**Recommendation.** Keep the native browser as the default and only required provider. Add **Postiz** first as an optional provider, self-hosted: the live France channel used 4 channels with up to 19 posts scheduled at once on Facebook and on Instagram, past the 3 channels and 10 queued posts of Buffer's free plan. Add **Buffer MCP** second for smaller calendars: it exposes post status and the failure message, and documents its rate limits. Treat **Metricool** as an analytics import first, because its hosted MCP has no documented delete and its API needs a paid plan. Official platform APIs stay a later extension.

## Why a handshake and not adapters

A provider is anything that can put a post on a platform: the owner's signed-in browser, a scheduling service's MCP server, its API, or the owner's own hands.

The planner is a Python CLI that the agent runs in a shell. MCP clients live inside the host, one per server, and a subprocess has no handle on them ([MCP architecture](https://modelcontextprotocol.io/docs/learn/architecture)). So the CLI cannot call Buffer's or Postiz's MCP tools, even when the host can.

The design follows from that:

1. The CLI issues an **operation**: item, fingerprint, provider, capability, the exact payload, and what evidence to bring back.
2. The **agent** performs it with whatever the host offers: an MCP tool call, browser steps through Yoke, or an instruction to the owner.
3. The agent passes the provider's response back to `record` as an evidence file. The CLI parses it with that provider's schema.
4. Verification uses a reading, from the platform or from the provider's list call.

This keeps the CLI free of tokens, network code and vendor SDKs, and it works the same in Claude Code, Codex and any Agent Skills host.

## Provider matrix

| | Native browser | Manual | Buffer MCP | Postiz (MCP, API or CLI) | Metricool MCP | Official APIs |
|---|---|---|---|---|---|---|
| Status | exists | exists implicitly | proposed, first | proposed, second | proposed, analytics first | later, extension |
| Cost to the user | none | none | free plan: 3 channels, 10 queued posts each | no free cloud plan; self-host free (AGPL) | free plan: 1 brand, 20 posts a month; API needs Advanced | free for Meta and YouTube within quotas; X is pay per use |
| Who holds credentials | owner's browser | owner | host's MCP client (OAuth) | host or `~/.postiz/credentials.json` | host's MCP client (OAuth) | owner, in a local file the CLI reads (extension only) |
| Write: schedule | yes | yes | `create_post` (`customScheduled`) | `integrationSchedulePostTool` | `post_schedule_post` (package) | yes |
| Write: delete | yes, owner-approved | yes | `delete_post`, only if allowed | `deletePostTool` (post stays live on the network) | not documented | yes |
| Read: scheduled list | yes (observed file) | owner reads | `list_posts` with status filter | `postsListTool` | `get_scheduled_posts` | yes |
| Status vocabulary | as the UI shows | as the UI shows | draft, needs_approval, scheduled, sending, sent, error | error state, `releaseId` "missing" | PENDING, PUBLISHING, PUBLISHED, ERROR, AWAITING_CONFIRMATION | per API |
| Failure message | UI text | owner | yes, on errored posts | yes | `detailedStatus` | per API |
| Documented rate limit | none; owner policy | none | free: 150 per 15 min, 600 per 24 h | 90 an hour on create-post | not documented | IG `content_publishing_limit`, FB Reels 30 a day, YouTube uploads 100 calls a day, X 100 posts per 15 min |
| Verification guarantee | `platform-readback` | `platform-readback` if the owner reads | `provider-status` | `provider-status` | `provider-status` | `provider-status` plus a platform read |
| Captions dropped risk | seen in the field with one composer for two platforms | low | not confirmed | not confirmed | not confirmed | low |

Cells marked "not documented" or "not confirmed" mean the vendor pages read on 19 December 2026 did not say. They do not mean the feature is absent.

## Shared policy every provider passes

| Rule | Applies to all providers |
|---|---|
| Login ledger and caps | Counted per platform login, whichever provider is used. Switching provider never resets a count |
| Restriction | Blocks the login for every provider. A Meta restriction is Meta's, not the tool's |
| Approval hash | Required before any provider operation |
| Lifecycle | Same states. A provider's "sent" is `submitted`, not `published_seen` |
| Quiet hours and ramp | Same |
| Readback | Caption compared with the reserved fingerprint |
| Delete | Owner-approved, per post, recorded |

**Never switch provider or account to get past a block.** The gate refuses an operation on a login with a `restriction`, `auth` or `unknown` block, for every provider. `SKILL.md` keeps the prose rule; the code enforces it.

## Mapping provider statuses to the lifecycle

| Provider status | Lifecycle |
|---|---|
| Buffer `scheduled`, Metricool `PENDING`, Postiz scheduled | `submitted_ok` after caption check, then `scheduled_seen` |
| Buffer `sending`, Metricool `PUBLISHING` | `scheduled_seen`, publication in progress |
| Buffer `sent` with `schedulingType: automatic`, Metricool `PUBLISHED` with `publicUrl` | `published_seen` (provider), upgradeable by a platform reading |
| Buffer `sent` with `schedulingType: notification`, Metricool `PUBLISHED` without `publicUrl` | `submitted`: a person still has to publish. Buffer and Metricool both say "sent" does not mean published in this mode |
| Buffer `error`, Metricool `ERROR` | `failed`, message classified by the provider's error table |
| Postiz `releaseId: "missing"` | `unknown`. Postiz's own workflow asks the user to check before reposting, which is the same rule |
| Metricool `AWAITING_CONFIRMATION` | `submitted` |

## Normalised errors per provider

Each provider gets a table in `errors.json` mapping its codes and messages to the classes in [errors fail closed](SECURITY_AND_RELIABILITY.md#errors-fail-closed). Starting points from the vendor docs:

- **Buffer.** GraphQL returns HTTP 200 with `MutationError`, `InvalidInputError` or `VoidMutationError`; HTTP 429 carries `Retry-After` and maps to `rate-limit`. Each MCP response carries the remaining quota, which the agent copies into the evidence so the ledger can record it.
- **Postiz.** HTTP 429 is `rate-limit`; 404 on DELETE means already deleted; 5xx is `transient` only if the request was a read, `unknown` if it was a create.
- **Metricool.** `ERROR` with `detailedStatus` text, matched against patterns. Media given by URL that is not public is scheduled without media, silently, per Metricool's API FAQ: the planner's readback must check media presence, not just the caption.
- **Browser.** Message patterns from field reports (1390008, "temporarily blocked", the Facebook link limit) plus `unknown` for everything else.

## Ids

Every provider descriptor names its id field. `record` refuses an id that does not fit the provider's format (numeric for Meta post ids, 11 characters for YouTube video ids, numeric for X).

A format check alone would **not** have stopped the 11 wrong ids recorded on 16 December 2026: they were long numbers taken from image file names, which look like post ids. Only the audit cross-check catches that class (SP-26): a recorded id that a complete covering reading does not show is reported.

## Host compatibility

| Host | How the skill is found | Can the agent call provider MCP tools | Notes |
|---|---|---|---|
| Claude Code | Plugin from `.claude-plugin/marketplace.json`, or `~/.claude/skills/` | yes, if the owner added the server | `${CLAUDE_PLUGIN_ROOT}` is not set in Bash tool commands, so `SKILL.md` must keep telling the agent to run `planner.py` by path |
| Codex | `$HOME/.agents/skills`, `$REPO_ROOT/.agents/skills`; plugins via `plugin.json` | yes, servers in `~/.codex/config.toml` | Codex docs no longer mention `~/.codex/skills`. An optional `agents/openai.yaml` can declare MCP tool dependencies |
| Other Agent Skills hosts | Copy the folder | depends on host | Only `name`, `description`, `license`, `compatibility`, `metadata`, `allowed-tools` are portable frontmatter. The current `SKILL.md` uses only portable keys |
| No MCP at all | any | no | Browser and manual providers cover everything; nothing in the core needs MCP |

## What stays out of the CLI

- **Credentials.** The CLI never reads a provider token, OAuth state or cookie. The only exception is the optional official API extension, which reads a token file the owner creates, and it is not on the critical path.
- **Vendor SDKs.** No `requests`, no `google-api-python-client`. If the API extension ships, it uses `urllib` from the standard library.
- **Provider-specific scheduling logic.** Buffer's queue slots and Metricool's best time to post are interesting, but the planner's schedule is the manifest. A provider's slot logic would make two sources of truth.

## Integrate rather than rebuild

| Capability | Integrate with | Reason |
|---|---|---|
| Metrics collection | Buffer `get_aggregated_post_metrics`, Metricool `get_metrics`, Postiz `postAnalyticsTool`, CSV exports | Each needs platform API access the planner should not hold |
| Media transcoding | FFmpeg, already optional | Not the planner's job; validation only |
| Short links with click counts | Postiz short links, or the owner's own | A link shortener is a hosted service |
| Asset generation | Owner's pipelines (Remotion, local models) | Out of scope |
| Calendar view | Export to `.ics` and HTML | Read-only views of the manifest |

## Adapter contribution guide (proposed outline)

1. Add `providers/<id>.json` with capabilities, id format, verification level, quota source and doc links.
2. Add the provider's rows to `errors.json` with a source URL for each.
3. Add an evidence parser only if the provider's response needs more than a JSON path.
4. Add fixtures under `tests/fixtures/providers/<id>/` copied from the provider's docs, never from a real account.
5. Add one test per lifecycle mapping row.
