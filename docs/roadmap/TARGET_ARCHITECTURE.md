# Target architecture

How social-planner should be built so that the [audit findings](REPOSITORY_AUDIT.md) cannot recur and new providers can be added without new safety code. Everything here is proposed; nothing is decided until the owner approves it.

**In one paragraph.** Keep the shape that works: a manifest as the plan, an append-only JSONL log as the history, state derived by replay, a CLI that decides and never acts. Change three things. First, a **ledger home** outside the manifest folder holds one ledger per platform login, so pacing follows the account and not the folder. Second, **one lock** covers every read-decide-append, so two agents cannot both get a yes. Third, items get an **explicit lifecycle** with content fingerprints, so "uploaded", "verified", "published" and "unknown" stop meaning the same thing. Providers (browser, Metricool, Buffer, Postiz, official APIs, manual) are descriptors plus evidence parsers, never code that holds credentials.

## Principles

1. **The CLI decides; the agent acts.** The CLI never holds a token, opens a browser or calls a platform. This keeps it free of credentials, ToS questions and network failure modes. The one possible exception, official APIs with the owner's own token, is an optional extension and is not on the critical path.
2. **Every safety rule is code.** If `SKILL.md` says "never", a refusal in `gate.py` enforces it. Prose rules are reminders of what the code does.
3. **Fail closed.** Unknown error, unknown outcome, stale evidence, missing lock, unknown log entry kind: each one stops the affected platform family until a reconcile or an owner decision.
4. **History is append-only and readable.** JSONL a person can open in an editor and an agent can `grep`. No binary store on the critical path.
5. **Standard library only** for the core. Optional tools (`ffprobe`) degrade to a recorded "unchecked", never to a silent pass.

## Components

```mermaid
flowchart TB
  subgraph Content repo, per project
    M[manifest.json<br/>items, rules, accounts]
    B[brand.json<br/>optional]
    O[observed/*.json<br/>readings with read_at]
    PL[planner-log.jsonl<br/>item lifecycle events]
  end
  subgraph Ledger home, per user
    LK[lock]
    LG[ledgers/&lt;login&gt;.jsonl<br/>uploads, errors, blocks, pause]
    RQ[requirements/*.json<br/>versioned platform rules]
  end
  CLI[planner CLI] -->|reads| M & B & O & RQ
  CLI -->|lock, replay, decide, append| LK
  LK --> PL & LG
  CLI -->|instructions + operation id| AG[Agent]
  AG -->|browser via Yoke, MCP tool, or by hand| P[(Platform or provider)]
  AG -->|record result + evidence| CLI
```

| Component | Owns | Does not own |
|---|---|---|
| Manifest | What should be posted: items, accounts, rules, approval hash | What happened |
| Item log (`planner-log.jsonl`) | Lifecycle events per item, readings applied, approvals | Pacing across manifests |
| Login ledger | Every upload attempt and outcome for one login, blocks, pauses, ramp state | Item content |
| Requirements registry | Platform limits with source, date and label | Owner policy, which stays in `rules` |
| Gate | Decisions: may this item be submitted now | Execution |
| Reconciler | Settling unknown and pending items from readings | Guessing |
| Provider descriptors | What each provider can do and how its evidence looks | Credentials |

## Lifecycle

The current code has two states that matter (pending, verified) and infers the rest. The target has explicit states, each set by one command, each with the evidence that set it.

```mermaid
stateDiagram-v2
  [*] --> planned
  planned --> approved: approve (plan hash)
  approved --> reserved: next (operation id, fingerprint)
  reserved --> submitted: record uploaded
  reserved --> ready_again: record error --outcome none
  reserved --> unknown: record error --outcome unknown / lease expired
  unknown --> submitted: reconcile finds it
  unknown --> ready_again: reconcile proves absence + owner
  submitted --> caption_mismatch: readback differs
  caption_mismatch --> submitted_ok: caption-fixed / owner accepts
  submitted --> submitted_ok: readback matches
  submitted_ok --> scheduled_seen: reading shows scheduled
  scheduled_seen --> published_seen: reading after time shows published
  scheduled_seen --> failed: reading shows failed
  published_seen --> gone: later reading lacks it
  submitted_ok --> changed: manifest fingerprint differs
  ready_again --> reserved
  planned --> expired: past expiry
```

| State | Means | Set by | Counts as done for `next` |
|---|---|---|---|
| `planned` | In the manifest, not approved | load | no |
| `approved` | Covered by an approved plan hash | `approve` | no |
| `reserved` | Issued to one agent with a lease | `next` | blocks other issues |
| `unknown` | Outcome not known (crash, timeout, closed tab) | `record --outcome unknown`, expired lease | yes, never reissued |
| `submitted` | Platform accepted it; readback pending or mismatched | `record uploaded` | yes |
| `submitted_ok` | Saved caption read back and matches the reserved fingerprint | `record uploaded` | yes |
| `scheduled_seen` | A reading shows it scheduled at the right slot | `audit --apply` | yes |
| `published_seen` | A reading after its time shows it published | `audit --apply` | yes |
| `failed` | A reading shows "Failed to publish" or similar | `audit --apply` | no, reported |
| `gone` | Previously seen, now absent from a covering reading | `audit --apply` | no, reported |
| `changed` | Manifest content differs from what was submitted | replay | reported; never auto-reissued |
| `expired` | Past `expires` before reservation | replay | no |

Two rules make this safe. **Nothing in `unknown`, `submitted` or later is ever issued again by `next`**: reissue needs `reconcile` plus an explicit `retry` with the owner's reason. **A verified post can later fail**: `failed` and `gone` are reachable from verified states, and `status` reports them as gaps (this fixes A9).

## Storage

The audit's critical findings (A1, A3) are about where state lives and who may write it. The comparison starts from those requirements, not from a preferred technology.

**Requirements.** One pacing count per platform login across any number of manifests (A3). Mutual exclusion from read to append (A1). Survives a crash mid-write (A2). Readable and fixable by a person. Standard library. Works on macOS, Linux and Windows. Migrates the live channel's existing log without losing counts.

| Option | A1 race | A3 cross-manifest | Crash safety | Readable | Portability | Migration | Complexity |
|---|---|---|---|---|---|---|---|
| Today: JSONL per manifest | no | no | torn tail stops all | yes | yes | none | lowest |
| JSONL per manifest + lock file | yes | no | as today | yes | needs Windows care | none | low |
| **Login ledger JSONL in a home dir + one lock** | yes | yes | torn tail quarantined | yes | needs Windows care | import old log | low |
| SQLite in a home dir (`sqlite3`, WAL) | yes | yes | transactional | needs a tool | good, poor on network drives | import old log | medium: schema migrations, two formats during transition |
| Git commits as the store | no, needs a lock anyway | only if one repo | yes | yes | needs git | import | high |
| A local daemon | yes | yes | yes | no | service management | import | high, against the solo-maintainer goal |

**Recommendation: login ledgers in a home directory, guarded by one lock.**

- **Home.** `$SOCIAL_PLANNER_HOME`, default `~/.local/state/social-planner` on macOS and Linux and `%LOCALAPPDATA%\social-planner` on Windows.
- **Ledger.** `ledgers/<login>.jsonl`. A manifest declares each account's login: `"accounts": {"main-ig": {"platform": "instagram", "login": "meta-nextvariable"}}`. Two manifests that name the same login share one ledger. A manifest that declares no login gets `meta-default` with a `validate` warning, which is the safe direction (everything shares one budget).
- **Lock.** `lock` in the home, created with `os.open(path, O_CREAT | O_EXCL)` and holding `{pid, host, command, started}`. Held from the first read to the last append. A lock older than 10 minutes whose pid is gone on this host is reported by `doctor`, never broken without `doctor --break-lock --reason`. One global lock is enough: contention at human speed is a few commands a minute.
- **Write order.** Under the lock: append to the login ledger first, then to the item log. A crash between the two leaves an upload counted but not attributed, which `reconcile` reports. The reverse order could leave an upload uncounted, so it is never used.
- **Torn tails.** `read_log` accepts a final line without a newline only if it parses; otherwise read-only commands report it and writes refuse until `doctor --repair` moves the fragment to `quarantine/<file>.<ts>.txt`. `append` writes a leading newline when the file does not end with one.
- **Why not SQLite first.** It solves A1 and A2 well but adds a second format during migration, makes the history harder for an agent to read, and does not solve A3 by itself: the real fix for A3 is the login key, which works in either store. SQLite stays the documented upgrade if someone needs several machines writing to one ledger, which no current user does.

**Backup and recovery.** Ledgers are small (the live channel's December log is under 200 entries). `doctor --backup` copies the home to a dated folder. Because state is derived, recovery is "restore files, replay". A lost ledger is detected by a manifest whose item log shows uploads the ledger lacks, and `next` refuses until `doctor` imports them.

## Mixed versions

The owner's live channel runs the installed plugin copy 0.1.0, which will not honour any lock or ledger designed here. Two facts follow.

- **Old readers.** `replay()` ignores unknown `cmd` values, so new entry kinds do not crash 0.1.0. They are also not enforced by it. The migration guide must say: upgrade the installed copy before using any feature that writes new entry kinds, and never run two versions against one log.
- **New readers.** Every entry gets `schema` (an integer, starting at 2). The new code refuses to write to a log whose newest entry has a higher `schema` than it knows, and refuses safety decisions when it meets an entry kind marked `"safety": true` that it does not understand.

## Provider abstraction

A provider is a way of getting a post onto a platform: the native browser, a scheduling service or an official API. The Python CLI cannot call MCP tools, because MCP clients live inside the host (Claude Code, Codex) and a subprocess has no handle on them ([MCP architecture](https://modelcontextprotocol.io/docs/learn/architecture)). So the contract is a handshake, not a function call.

```mermaid
sequenceDiagram
  participant A as Agent
  participant C as planner CLI
  participant P as Provider (browser, MCP, API, hand)
  A->>C: next --apply --provider buffer-mcp
  C->>C: lock, check policy, reserve op_7f3a
  C-->>A: operation {id, item, fingerprint, capability, payload, verify_with}
  A->>P: perform (MCP tool call, browser steps, or API)
  P-->>A: provider response (id, status)
  A->>C: record op_7f3a --result uploaded --evidence resp.json
  C->>C: parse evidence with provider schema, compare fingerprint
  A->>P: read back (list scheduled posts)
  A->>C: audit --apply reading.json
```

Each provider is a JSON descriptor in `providers/` plus, where needed, a small evidence parser:

```json
{
  "id": "buffer-mcp",
  "kind": "mcp",
  "label": "Buffer MCP server",
  "auth": "owner-held OAuth in the host; the CLI never sees it",
  "capabilities": {"schedule": true, "publish_now": true, "delete": "not confirmed", "read_scheduled": true, "read_metrics": true},
  "platforms": ["instagram", "facebook", "youtube", "x"],
  "id_field": "id",
  "verification": "provider-status",
  "quota_source": "provider",
  "notes_url": "https://buffer.com/mcp"
}
```

| Field | Why it exists |
|---|---|
| `capabilities` | `next` refuses an operation the provider cannot do, and `audit` knows whether it can trust the provider's read path |
| `verification` | `platform-readback` (browser reads the platform itself), `provider-status` (the provider says it is scheduled), or `none`. Only `platform-readback` can reach `published_seen` without a second reading |
| `quota_source` | Whose limit applies. A provider limit never replaces the owner's policy, it adds to it |
| `id_field` | Where the provider id is in evidence, so A11 cannot happen through a provider |

**Shared policy.** All providers pass through the same gate: login ledger, pacing, quiet hours, blocks, approval hash, lifecycle. Choosing a different provider never resets a count. A restriction on a login blocks every provider for that login, because the restriction is Meta's and switching tools to get around it is exactly what the project forbids.

**Normalised errors.** Provider errors map to the same classes as browser errors (`restriction`, `rate-limit`, `auth`, `content-rejected`, `composer-refused`, `transient`, `unknown`) through a per-provider table. An unmapped error is `unknown`, which blocks.

## Content registry

The manifest stays the registry. A database of content is out of scope for a tool whose users keep renders and captions in their own repositories.

| Concept | Where | New field |
|---|---|---|
| Identity | item `id` | none |
| Fingerprint | computed: sha256 of platform, account, kind, caption, title, render hash, scheduled | none; stored in the log at `next` and `record` |
| Variants | items sharing `group`, distinguished by `platform` and `language` | none |
| Revisions | the item log keeps every fingerprint; `changed` is derived | none |
| Campaign, product | `topic` today | `campaign` (optional), `product` (optional) |
| Expiry | | `expires` (local time); `next` refuses after it |
| Approval | | top-level `approval: {hash, by, at}`, written by `approve` |
| Brand profile | `brand.json` beside the manifest | voice notes, banned words, required credits, hashtags, link policy |

## Proposed layout

```
skills/social-planner/
  SKILL.md
  planner.py
  social_planner/
    cli.py            commands only
    gate.py           decisions
    lifecycle.py      states and transitions
    store/
      home.py         ledger home, login keys
      lock.py         O_EXCL lock, stale detection
      jsonl.py        read with torn-tail handling, append with fsync
      migrate.py      import of version 1 logs
    errors.py         classification table and matcher
    policy.py         pacing, quiet hours, ramp (from feat/volume-ramp)
    evidence.py       reading freshness, coverage, id checks
    requirements.py   loads requirements/*.json
    providers.py      loads providers/*.json, evidence parsers
    (existing: audit, match, captions, drafts, stories, variety, media, validate, render)
  requirements/       meta.json, youtube.json, x.json
  providers/          browser.json, manual.json, buffer-mcp.json, metricool-mcp.json, postiz.json
docs/
  roadmap/            these documents
  requirements.md     generated table from requirements/*.json
```

The package stays one folder with no build step, so the Agent Skills install (copy the folder) keeps working.
