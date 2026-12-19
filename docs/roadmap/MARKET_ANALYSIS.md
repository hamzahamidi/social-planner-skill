# Market analysis

What comparable tools do, what social-planner should borrow, integrate with or leave alone, and which claims the evidence supports. Every fact below was read on a vendor page, a licence file, an OpenAPI spec or source code on **19 December 2026**. Links are inline and collected in [REFERENCES.md](REFERENCES.md).

"Not confirmed" means the pages read did not say; it does not mean the tool lacks the feature.

## The short version

- **Everyone now ships MCP.** Buffer, Metricool, Postiz, Mixpost, Publer, Hootsuite, Postbase and OpusClip all have an MCP server, and Buffer, Postiz, Mixpost and Postbase also ship a CLI or Agent Skill. "Agent-native" is no longer a differentiator on its own.
- **None found is local-first.** Every tool found either runs a server (Postiz, Mixpost, Postbase need Postgres or MySQL, Redis, a scheduler) or is a hosted service. None keeps the plan in local files and audits the platforms against it.
- **Verification after publishing is rare and thin.** Most report a provider status ("sent", "published"). Only Postiz and Postbase document an "uncertain outcome, check before reposting" path, and only Postbase documents idempotent creates. None documents reading the saved caption back from the platform.
- **Free tiers with agent access exist.** Buffer (MCP and API on Free: 3 channels, 10 queued posts each) and Metricool (MCP on Free: 1 brand, 20 posts a month) are viable optional providers for a free tool. Postiz, Postbase, Mixpost Cloud, Publer API, Hootsuite and OpusClip MCP need a paid plan or a self-hosted server.

## Feature matrix

| | social-planner 0.3.0 | Buffer | Metricool | Postiz | Mixpost | Publer | Hootsuite | Postbase | OpusClip |
|---|---|---|---|---|---|---|---|---|---|
| Model | MIT CLI + skill, local files | closed SaaS | closed SaaS | AGPL-3.0, cloud or self-host | AGPL-3.0 Lite; paid Pro, Cloud | closed SaaS | closed SaaS | AGPL-3.0, cloud or self-host | closed SaaS |
| Needs a server or account | no | account | account | server or account | server or account | account | account | server or account | account |
| Networks | 4 (YouTube, Facebook, Instagram, X) | 12 | 10 publish | 34 by docs | Lite 5, Pro 12 | 13 | 12 profile types | 6, 3 more "coming soon" | 6 by API docs |
| Free plan | everything | 3 channels, 10 queued each | 1 brand, 20 posts a month | none (self-host free) | Lite self-host, no API | 3 accounts, 10 queued each | none | none (self-host free) | Free plan, MCP needs paid |
| MCP | no (is a skill) | remote, 20 tools, on Free | remote (Free) and PyPI stdio (Advanced, 28 tools) | remote, 22 documented tools | remote, 41 tools labelled read, write, destructive | remote, tool names not published | 4 servers, names not published | remote and npm, 11 tools | remote, 50 tools |
| CLI or Agent Skill | yes, both | CLI `@bufferapp/cli`, installs a skill | not documented | `postiz` CLI + `SKILL.md` | Go CLI `mixpost` for agents | not documented | not documented | skills repo | not documented |
| Publishing path | owner's browser | official APIs | official APIs | official APIs; Skool via a cookie-based extension | official APIs | official APIs | official APIs | official APIs | official APIs |
| Approval | prose rule; `--owner-approved` on deletes | Team plan | Advanced plan | preview link, does not block | Pro; nobody approves their own post | Business | Advanced | not confirmed | host asks on each write |
| Idempotent create | no | not confirmed | not confirmed | not confirmed | not confirmed | not confirmed | not confirmed | yes, keys never expire | not confirmed |
| Uncertain outcome handling | none (A5 in the [audit](REPOSITORY_AUDIT.md)) | not confirmed | not confirmed | "We couldn't confirm your post" alert (source) | not confirmed | not confirmed | not confirmed | never auto-retries when the platform may have it (source) | not confirmed |
| Status after publish | caption readback from the platform | scheduled, sending, sent, error | PENDING, PUBLISHING, PUBLISHED with URL, ERROR | ERROR, `releaseId` "missing" | published, failed, webhooks | job status poll, `failures` | SENT, SEND_FAILED_PERMANENTLY | per-channel URL, error, retry time | not documented |
| Caption readback from the platform | yes | not documented | not documented | not documented | not documented | not documented | not documented | not documented | not documented |
| Pacing below platform caps | Meta: 3 a session, 120 s, 10 a day | rate limits on its own API | not confirmed | 90 creates an hour | 429 only | per-network daily caps by plan | 429 only | 60 creates an hour | 1 publish a second |
| Pre-publish media check | ffprobe duration, codec presence | at create | composer warnings | composer rules | scheduled posts only | per-file `validity` by network and type | MIME and size | not confirmed | not confirmed |
| Analytics | none | per-post and aggregated, 31 days on Free | 30 days on Free, ads, competitors | 7, 30 or 90 days | basic in Lite | insights, CSV and PDF export | by plan | per post | not confirmed |
| Calendar audit against live state | yes (`audit`, `drafts`, `stories`) | not documented | not documented | not documented | not documented | not documented | not documented | not documented | not documented |
| Topic mix rules | yes | not documented | not documented | not documented | not documented | not documented | not documented | not documented | not documented |

## Tool notes

**[Buffer](https://developers.buffer.com/guides/integrations/mcp.html).** The best-documented MCP: 20 named tools, the remaining quota in every response, `delete_post` only when `allowedActions` allows it, status filter on `list_posts` and the failure message on errored posts. Rate limits on Free are 150 requests per 15 minutes and 600 per 24 hours ([limits](https://developers.buffer.com/guides/api-limits.html)). Its own docs warn that `create_post` can publish at once and `delete_post` cannot be undone, and recommend keeping the host's approval prompts on. Notification-mode posts show "sent" without being published. **Best first optional provider.**

**[Metricool](https://help.metricool.com/mcp-limits-and-plan-requirements-h72jg.md).** Hosted MCP on every plan including Free; the PyPI package has 28 tools but needs the Advanced plan. Write tools are schedule and update only, no delete documented. Its API reports per-network status with the public URL. A documented trap: media given by a URL that is not public is scheduled **without the media, silently** ([API FAQ](https://help.metricool.com/common-questions-and-errors-when-using-the-api-8x9nq.md)), which is exactly the class of silent loss readback exists to catch. **Best used for analytics import.**

**[Postiz](https://github.com/gitroomhq/postiz-app).** AGPL-3.0, 44,142 stars, the widest network list, every agent surface (MCP, CLI, skill, n8n node). No free cloud plan; self-hosting needs Postgres, Redis and Temporal. Its workflow source sends "We couldn't confirm your post" when a platform accepted a post but confirmation failed, and marks missing release ids. Self-hosted token encryption is off by default ([docs](https://docs.postiz.com/self-host/configuration/token-encryption.md)). The Skool integration uses a browser extension with session cookies, which its own docs warn can break platform terms. **Optional provider for self-hosters; licence means integrate over its API, never copy code into an MIT core.**

**[Mixpost](https://docs.mixpost.app/mcp/tools).** The MCP labels each of its 41 tools read, write or destructive, and its approval rule (nobody approves their own post; scheduling fails if no other approver exists) applies to agents. Its new Go CLI is aimed at agents in a shell. Lite is free but has no API or MCP. **Borrow the labelling and the separation of approver and author.**

**[Publer](https://publer.com/docs/getting-started/rate-limits).** Publishes per-network daily caps per plan (Instagram posts and Reels 15, 20 or 25 a day; YouTube 5, 10 or 15) and returns a per-file `validity` object by network and post type before posting ([media handling](https://publer.com/docs/posting/create-posts/media-handling.md)). It documents two silent failure cases in its create endpoint. API and MCP need the Business plan. **Borrow the validity matrix idea for the requirements registry.**

**[Hootsuite](https://www.hootsuite.com/integrations/mcp).** Four MCP servers by role, SOC 2 Type II, from $99 a month, no free plan. Message states include `SEND_FAILED_PERMANENTLY`. **Not a provider target for a free tool.**

**[Postbase](https://github.com/postbasehq/postbase).** AGPL-3.0, 33 stars, about three months old. The closest in spirit: idempotency keys that never expire, per-channel live URL after publishing, and a publish loop that never retries automatically when the platform may already have the post ([source](https://github.com/postbasehq/postbase/blob/main/lib/publish/run.ts)). **Borrow the idempotency and uncertain-outcome rules; too young to depend on.**

**[OpusClip](https://help.opus.pro/api-reference/agent-setup.md).** A clipper with a scheduler: 50 MCP tools, host approval on every write, credits per minute. No documented status check after publishing. **Out of scope; repurposing is not this tool's job.**

**Others.** [Ayrshare](https://github.com/ayrshare/ayrshare-social-media-api-claude-plugin) ships a Claude Code plugin with a `PreToolUse` hook that asks before `create_post` (from $149 a month). [Typefully](https://support.typefully.com/en/articles/13128440-typefully-mcp-server) pairs a remote MCP for chat hosts with an Agent Skill for coding agents. [TryPost](https://github.com/trypostit/trypost) (AGPL) claims "agent parity": the agent gets the app's rules and approvals. [Zernio](https://zernio.com/pricing) (formerly Late) offers 1 to 2 accounts free. [n8n](https://github.com/n8n-io/n8n) is under the Sustainable Use License, which is not an open-source licence.

## What social-planner already has

- **Caption readback** from the platform after every upload. No other tool reviewed documents this.
- **Calendar audit** of what the platforms show against the plan: missing days, ghosts, unplanned posts, Story weeks, drafts safe to delete.
- **Topic mix rules** across products and series.
- **Pacing** tuned to a real restriction, enforced in code.
- **No server, no account, no dependency**, which no competitor offers.

## What it lacks

| Gap | Seen in | Priority |
|---|---|---|
| Idempotent reservation and an "unknown outcome" state | Postbase, Postiz | first ([audit](REPOSITORY_AUDIT.md) A1, A5) |
| Approval that binds content | Mixpost, Buffer Team, Metricool Advanced | first |
| Read, write and destructive labels on every command | Mixpost MCP | early, cheap |
| Per-file validity by network and type | Publer | requirements registry |
| Status vocabulary after publishing | Buffer, Metricool, Hootsuite | lifecycle |
| Any analytics | all | after safety |
| Providers other than the browser | all | after the lifecycle |
| CI, release automation | | early, cheap |

## Integrate rather than rebuild

| Need | Integrate | Do not build |
|---|---|---|
| API publishing to 10+ networks | Buffer MCP, Postiz, Metricool | platform API clients for each network |
| Metrics collection | Buffer, Metricool, Postiz, platform CSV exports | a metrics collector |
| Clipping and repurposing | OpusClip, Postiz clipping, the owner's pipeline | a clipper |
| Short links with click counts | Postiz, or the owner's own redirect | a link shortener |
| Best time to post | Metricool, Mixpost | a recommender |

## What would add needless complexity

- A web dashboard. Plain tables and a static HTML calendar cover the need.
- A database server or a daemon. The [storage comparison](TARGET_ARCHITECTURE.md#storage) shows JSONL plus a lock meets every requirement.
- Supporting 30 networks directly. Providers already do.
- AI generation of captions or images inside the CLI. The agent host already has a model.
- Social listening, inbox, competitors. Different products.

## Real differentiation

1. **Proof, not status.** The platform's own saved caption, compared with the approved content. Providers document what they sent; social-planner checks what the platform kept.
2. **A gate that refuses, in code, across every provider.** A restriction on a login blocks Buffer, Postiz and the browser alike. Competitors' limits protect their own API, not the creator's account.
3. **Local plan as code.** The calendar lives in the creator's repository beside the renders and captions, diffable and reviewable.
4. **Audit of reality.** Gaps, ghosts, drafts and mix, read from what the platforms show.
5. **Zero cost and zero lock-in.** Usable with only a browser; providers are optional.

## Claims the evidence cannot support

| Claim sometimes made | Evidence |
|---|---|
| "The only agent-native social tool" | False: eight competitors ship MCP, four ship a CLI or skill |
| "Competitors do not verify posts" | Overstated: Buffer, Metricool, Postbase and Hootsuite report per-post status; Postbase returns the live URL. The defensible claim is narrower: none documented reads the saved caption back |
| "Avoids Meta restrictions" | One field report. See [product vision](PRODUCT_VISION.md#claims-to-avoid-until-there-is-evidence) |
| "Postiz is fully API-based" | Its docs describe a cookie-based browser extension for Skool |
| Any competitor's SOC 2 status except Hootsuite | Not confirmed on the pages read |
| Buffer's API key count on Free | The pricing page says 5, the limits guide says 1 |
| Instagram's API publishing limit | Meta's own page says both 100 and 50; the `content_publishing_limit` reference says "currently 50" |

## Licences and what they allow

| Licence | Tools | Effect on an MIT core |
|---|---|---|
| AGPL-3.0 | Postiz, Mixpost Lite, Postbase, TryPost | Integrate over their API or MCP only. Copying code would put AGPL terms on the combined work |
| ISC | Buffer CLI | Permissive; still integrate rather than vendor |
| MIT | Typefully skills, SocialClaw client, Mixpost CLI | Permissive |
| Proprietary | Buffer, Metricool, Publer, Hootsuite, OpusClip, Zernio | API terms apply to the user's own account |
| Sustainable Use License | n8n | Not open source; recipes only |
