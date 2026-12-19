# social-planner roadmap

An audit of social-planner 0.3.0, a review of comparable tools, and a proposed path to a local-first, agent-native "social media as code" engine that one maintainer can keep up. Written on 19 December 2026. Everything here is a proposal for the owner; nothing is scheduled.

## Read in this order

| Document | Answers |
|---|---|
| [REPOSITORY_AUDIT.md](REPOSITORY_AUDIT.md) | What is wrong today, with a reproduction for each confirmed finding |
| [MARKET_ANALYSIS.md](MARKET_ANALYSIS.md) | What Buffer, Metricool, Postiz, Mixpost, Publer, Hootsuite, Postbase, OpusClip and others do |
| [PRODUCT_VISION.md](PRODUCT_VISION.md) | Positioning, users, real workflows, options weighed and rejected |
| [TARGET_ARCHITECTURE.md](TARGET_ARCHITECTURE.md) | Storage, lifecycle, provider abstraction, layout |
| [SECURITY_AND_RELIABILITY.md](SECURITY_AND_RELIABILITY.md) | The validate to report flow, errors, recovery, approvals |
| [PROVIDER_INTEGRATIONS.md](PROVIDER_INTEGRATIONS.md) | Browser, Buffer, Postiz, Metricool, APIs, manual; host compatibility |
| [PLATFORM_REQUIREMENTS.md](PLATFORM_REQUIREMENTS.md) | Versioned platform limits with source and confidence label |
| [ANALYTICS_SPEC.md](ANALYTICS_SPEC.md) | Local metrics, equal-age comparison, experiments |
| [ROADMAP.md](ROADMAP.md) | Prioritisation, milestones, adoption, success metrics |
| [BACKLOG.md](BACKLOG.md) | Implementation-ready tasks SP-01 to SP-84 |
| [REFERENCES.md](REFERENCES.md) | Every source, read on 19 December 2026 |

## Summary

### Five biggest weaknesses

1. **The gate assumes one writer.** Two agents reading the log at once are both told to upload the same item (A1). Nothing locks the read-decide-append cycle.
2. **The Meta budget follows the folder, not the login.** A second manifest gets a fresh 24 h budget, so two manifests allow 20 uploads, the volume that preceded error 1390008 (A3).
3. **"Don't know" is treated as "nothing happened".** An error record, an `unblock` of a caption mismatch, or an unrelated narrower audit all make `next` hand out an item that may already be live (A5, A6, A12b).
4. **Errors fail open.** A "You're temporarily blocked" message without a listed code sets no block, though `SKILL.md` says it does (A4). `unblock` without `--kind` also lifts a restriction (A14).
5. **Verification is not bound to content or time.** The readback compares with today's manifest, not the one issued; "verified" never expires even when the platform later shows the post failed; recorded ids are never checked (11 of 12 were wrong on 16 December) (A7, A9, A11).

### Five most valuable ideas from the market

1. **Idempotent reservation and an `unknown` state that is never auto-retried**, as Postbase does in its publish loop and Postiz does with "We couldn't confirm your post".
2. **Approval that binds content**: a plan hash the owner approves, with the author never the approver, after Mixpost's MCP rules.
3. **A per-file, per-network validity check** before upload, after Publer's `validity` object, backed by a requirements registry with sources and confidence labels.
4. **Buffer MCP as the first optional provider**: free plan, 20 documented tools, quota in every response, status and failure message per post.
5. **Read, write and destructive labels on every command**, after Mixpost's 41 labelled MCP tools, so hosts and owners can gate by effect.

### Recommended positioning

The safety and verification layer between an AI agent and a creator's accounts: a local plan, a gate that refuses in code across every provider, and a readback that proves what the platform saved. Not another scheduler. Works with only a browser, and on top of Buffer, Postiz or Metricool when the owner wants.

### Recommended architecture

Keep the manifest, the append-only JSONL log and state derived by replay. Add a per-user ledger home with one ledger per platform login and one lock around every read-decide-append. Give items explicit lifecycle states with content fingerprints.

Treat providers as JSON descriptors plus evidence parsers driven through an operation handshake, because a Python CLI cannot call the host's MCP tools. Standard library only. SQLite stays a documented upgrade, not the default.

### First ten engineering tasks

SP-01 CI on three operating systems; SP-08 live evidence per item; SP-09 never reissue an uploaded item; SP-04 `unblock` names its block; SP-06 safe append and torn-tail report; SP-15 schema field on entries; SP-11 lock; SP-12 atomic reservation; SP-10 ledger home and login identity; SP-13 migration of version 1 logs. Details in [BACKLOG.md](BACKLOG.md#first-ten-in-order).

### Release roadmap

M0 hygiene (patch), then M1 one writer and one budget, M2 honest states, M3 volume rules (the approved `feat/volume-ramp`, amended), M4 requirements registry, M5 plan, diff and approve, M6 providers, M7 analytics, M8 calendar and content, then 1.0. Stopping after M2 fixes every critical and high finding.

### Do not build

A web dashboard, a database server or daemon, direct support for 30 networks, in-CLI AI generation, competitor benchmarking, social listening, an inbox, two-way calendar sync, community rule checks, virality scores, cross-platform metric totals, any credential handling in the core, anything that helps get past a platform limit.

### Decisions, 19 December 2026

The owner asked for each open choice to follow the numbers. The numbers come from the 6 live planner logs: 94 uploads, 77 of them Meta, on 2 Meta logins between 14 and 18 December 2026. They hold 1 error and 0 restrictions. Where a sample is 0 or 1, the decision takes the option that fails closed.

| Question | Decision | Evidence |
|---|---|---|
| Ledger home outside the content repository | Yes, with `$SOCIAL_PLANNER_HOME` as the fallback (built in M1) | A3: a budget per folder let two manifests reach 20 uploads in 24 h, the volume that preceded error 1390008 |
| Composer refusal resets the ramp (SP-31) | No. Only `restriction`, `content-rejected`, `unknown` and `rate-limit` reset it | The 1 error was the Facebook link limit. It saved nothing, and 37 Meta uploads followed on that login without a restriction |
| Cap rises after 7 idle days | No. Only days with a Meta upload count | No log ran above 10 Meta uploads in any 24 h, so nothing supports 12 or 14 yet. An idle day adds no evidence |
| Link refusal with `--outcome none` takes a slot (A15) | No, as built in M2 | Counting it cost 1 of 10 slots on 15 December for a post that was never saved |
| `link_quota` on by default | No. Stories never count | 13 Facebook Stories with a link went up after the "all 8 used" message. 7 of the 8 links were posted outside the planner, so a ledger count would have missed the refusal. The limit is 1 observation on 1 Page |
| Order of M3 | After M2 runs 7 days on the live channel with no restriction | M2 has 0 live days. The only restriction on record came at about 20 uploads in a day |
| Approval strength | Hash and name, default `"none"` with a warning; `approval.txt` not built | Backward compatibility is a non-negotiable. No log shows an unapproved upload |
| First provider (M6) | Postiz self-hosted first, Buffer second; the browser stays the default | On 1 login, the live deployment used 4 channels with up to 19 Facebook and 19 Instagram posts scheduled at once. Buffer's free plan allows 3 channels and 10 queued posts each. Postiz allows 90 creates an hour against a peak of 10 a day |
| Upgrading the live 0.1.0 copy | After M0 to M2 are released and the migration step is run | The live channel keeps 0.1.0 until then |
| Repro tests | Kept in the repository, each flipped as its fix lands | Done in M0 to M2 |

M6 still needs an owner install of Postiz before any live call. Nothing in it runs without that.
