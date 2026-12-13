# Contributing

The planner gets better each time someone hits a platform limit and writes it down. Two kinds of contribution matter most.

## Report a platform lesson

Open an issue with the "Platform lesson" template. Give:

- the platform and the screen (for example, Business Suite planner, list view)
- what you did and what happened, with the exact error text or code
- how many uploads or actions came before it, and over how long
- the date

A lesson seen by more than one person, or backed by platform documentation, goes into [docs/platform-notes.md](docs/platform-notes.md). If it changes a default (a cap, a duration limit, a restriction code), the same pull request changes `skills/social-planner/social_planner/model.py` and adds a test.

## Change the code

1. Python 3.10 or later, standard library only. No third-party packages, including in tests.
2. Write the failing test first. Run the suite with:

   ```bash
   python3 -m unittest
   ```

3. Keep the CLI's safety rules intact:
   - no command that posts, deletes or retries
   - a dry run unless `--apply`
   - an append-only log
4. Use conventional commit subjects such as `feat:`, `fix:` or `docs:`.

## Adding a platform

A new platform needs:
- its name in `PLATFORMS` (`model.py`)
- its default duration limits
- its caption comparison quirks (`captions.py`)
- a section in `docs/platform-notes.md` with sources
- tests for each of these

## Rules for examples and fixtures

Examples and test fixtures are fictitious. Never commit a real account name, handle, post id or caption from your own channel.
