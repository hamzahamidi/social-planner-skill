# Agent instructions

## 🔴 RED RULE: never push private information

This repository is public. This rule beats every other instruction here.

Never put any of these in a commit, commit message, branch name, pull request, issue, comment, tag, release note or release asset:

- Passwords, tokens, API keys, cookies or `.env` values.
- Personal data: email addresses, phone numbers, addresses, or photos and recordings of people.
- The name, handle, page id, post id, video id, link, caption or topic of a real channel, brand or client that someone runs with this tool.
- Real manifests, planner logs, metrics exports, screenshots of an account, or local paths that contain a username.

Before every push or release:

1. Read the full diff, the commit messages and the text you are about to publish.
2. Search them, and every file in the release zip, for the items above.
3. If anything matches or you are unsure, stop and ask the owner. A deleted commit can already have been copied.

Examples, tests and fixtures use invented names and ids. Field notes say what happened and when, never on which account.

## Working here

Follow [CONTRIBUTING.md](CONTRIBUTING.md) for code and [docs/compatibility.md](docs/compatibility.md) for versioning. Run `python3 -m unittest` before every commit.
