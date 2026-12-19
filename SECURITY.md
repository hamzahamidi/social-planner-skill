# Security

## Reporting a problem

Open a [private security advisory](https://github.com/hamzahamidi/social-planner-skill/security/advisories/new) on GitHub. Do not open a public issue for something that could let an agent post, delete or bypass a block without the owner's yes.

## What the planner never does

- It holds no password, token or cookie, and makes no network call. The agent posts through its own browser or tools.
- It never deletes a log entry. Problems in the log are reported with their line number.
- It never lifts a block by itself. A restriction ends only through `unblock --kind restriction` with the owner's words. A caption mismatch also ends when a `caption-fixed` readback matches.

## What counts as a security bug

- Any path where `next` issues an upload that the rules should refuse.
- Any path where a block is lifted, or a cap is exceeded, without a log entry that shows why.
- Anything that writes a secret to the log or to stdout.
