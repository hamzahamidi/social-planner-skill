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

## Adding a provider

A provider is anything that can put a post on a platform for the agent: a scheduling service's MCP server or API, the browser, or the owner. The CLI never calls one. The agent's host makes the call and saves the response to a file, and the CLI parses that file as evidence. A provider adapter is therefore data and a parser, never network code or a vendor SDK.

1. **Descriptor.** Add `skills/social-planner/social_planner/data/providers/<id>.json`. `providers.check` validates it, and `tests/test_providers.py` runs that check on every shipped file. It needs:
   - `role`: `optional`, `read-only` or `manual` (`default` is the browser)
   - `capabilities` from `schedule`, `delete`, `read-list`, `read-metrics`, and one `operations` entry per capability naming the MCP tool, the API call and the evidence `call` it produces
   - `verification`: `provider-status`, or `platform-readback` when the caption is read on the platform
   - `platforms`: the provider's names for `facebook`, `instagram`, `youtube` and `x`
   - `id_field` and `id_pattern` for the provider's post id. It is stored as `provider_post_id`, never as `platform_id`
   - `statuses`: every documented status mapped to `scheduled_seen`, `published_seen`, `submitted`, `failed`, `unknown` or `unsettled`. A status the map does not know is an error, never a pass
   - `rate_limits`: each with a `source` URL and the date it was `read`. Put the number in the [requirements registry](docs/requirements.md) and point to its id with `requirement`
   - `docs` and `read`: the pages you read and when
2. **Error table.** Add the provider's rows to `errors` in the descriptor, each with a `class`, an `outcome` and a `source` URL. Match on `http` (a code or `5xx`), `code`, `typename`, `mcp` or a message `pattern`. Anything unmatched is `unknown`, which blocks a Meta login until `reconcile`. A 5xx on a create is `unknown`: the post may exist. Error tables stay inside the descriptor, so a provider row never changes how a browser error is classified.
3. **Evidence parser.** Add a parser in `evidence.py` only when the response needs more than reading a few fields. Parse the documented shape and nothing else: a missing field, an unknown status or an extra wrapper is a clear `EvidenceError` that tells the agent to record the upload as `unknown`.
4. **Fixtures.** Add them under `tests/fixtures/providers/<id>/`, built from the provider's documentation, never from a real account. Each fixture is an evidence file whose `source` names the doc page and whose `note` gives the date it was read and says when the shape came from a schema rather than a sample.
5. **Tests.** Add one test per row of the status map and per error row, plus: a create that returns 5xx is `unknown`; a restriction on the login refuses the provider's operation; a saved post list settles an item at `scheduled_seen`.
6. **Live checks.** Add a section to [docs/providers-live-checks.md](docs/providers-live-checks.md) with the checks the owner makes before trusting the adapter.

## Rules for examples and fixtures

Examples and test fixtures are fictitious. Never commit a real account name, handle, post id or caption from your own channel.
