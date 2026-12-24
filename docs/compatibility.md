# Compatibility

What a release promises to keep, and where it has been run.

## The contract

A change to anything below that breaks an existing user is a major release. Adding to it is a minor release. A fix that keeps it is a patch. Until 1.0.0, a minor release may still break it, and its [changelog](../CHANGELOG.md) entry says how to migrate.

| Part | Today | Compatible change | Breaking change |
|---|---|---|---|
| Manifest | `"version": 1` | a new optional key or rule | a key removed, renamed or made required; a default that refuses more |
| Log and ledger | schema 3 (`"schema"` on every entry) | a new entry type or field that older planners ignore | an entry older planners misread. A newer schema makes older planners refuse to write |
| Command names and arguments | `commands` lists them | a new command or optional flag | a command or flag removed or renamed |
| Exit codes | 0 ok, 1 findings or refusal, 2 bad input | none | any change |
| `--json` output | the keys each command prints | a new key | a key removed or renamed, or its type changed |
| Data files under `social_planner/data/` | `errors.json`, `requirements/`, `strategy/`, `audience/` and each later folder | new entries | an id removed or renamed |

A stricter safety default is still a breaking change and waits for a major release, with a `validate` warning in the minor releases before it. `rules.approval` is the current example: it defaults to `"none"` and warns.

## Where it runs

| What | Tested |
|---|---|
| Python | 3.10 and 3.13 in CI |
| Operating systems | Ubuntu, macOS and Windows in CI, one run per pull request ([workflow](../.github/workflows/test.yml)) |
| FFmpeg checks | Ubuntu CI runs the live `ffprobe` tests; other jobs skip them when FFmpeg is missing |
| Claude Code | used daily on macOS to run a live channel |
| Codex and other Agent Skills hosts | install by copying `skills/social-planner` into `~/.agents/skills`. The root `plugin.json` follows the [Agent Plugins layout](https://developers.openai.com/codex/plugins/build) |

## Releases

The owner builds each release by hand and attaches the zip with `SHA256SUMS`. Before tagging, run:

```bash
python3 .github/scripts/release_check.py v0.10.0
```

It fails when the tag differs from `social_planner/__init__.py`, `.claude-plugin/plugin.json` or `plugin.json`, or when `CHANGELOG.md` has no section for the version. It builds the zip with fixed timestamps, so two builds of one commit share a SHA-256, then unpacks it and runs `--version`, `commands` and `requirements` from the copy, which fails when a data file is missing. Pushing the tag runs the same check in the [release-check workflow](../.github/workflows/release-check.yml), which publishes nothing.
