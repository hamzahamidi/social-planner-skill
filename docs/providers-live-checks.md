# Provider live checks

The provider adapters were built from the vendors' public documentation, read on 19 December 2026. None of them has been run against a live account: no account was created, no API was called and nothing was connected. The fixtures in `tests/fixtures/providers/` are fictitious data in the documented shapes. Where a doc gave a schema and no sample, the fixture says so in its `note`.

Make these checks before trusting an adapter with a real channel. Use a test channel and a test manifest with its own planner home (`SOCIAL_PLANNER_HOME=/tmp/sp-check`), so the checks never touch the live ledger. Save every response exactly as returned. When a check fails, the parser refuses with a clear error: fix the descriptor or the parser in a pull request, add the saved response (with ids and captions replaced) as a fixture, and run the suite.

## Every provider

1. Write each evidence file by hand from the response:

   ```json
   {"provider": "postiz", "call": "create", "via": "api", "read_at": "2026-12-20T10:05:00+01:00",
    "http_status": 201, "response": <the body as returned>}
   ```

   For an MCP tool, use `"via": "mcp"`, leave out `http_status`, and paste the tool's result as `response`.
2. Run `evidence FILE` on each saved response before `record`. It writes nothing and shows what the parser reads: post id, network name, time, status and the state it maps to.
3. Check that `record ID --evidence FILE --apply` moves the item to the state the table in the provider's section says.

## Postiz

| Check | How | Expected |
|---|---|---|
| 1. Create response | Install Postiz (self-hosted) and connect one test Instagram or Facebook channel. Run `next --item ID --provider postiz --apply`, then `POST /public/v1/posts` with `type: "schedule"` for that one channel. Save the body and the status code | A list with one `{"postId", "integration"}` object; note the status code (200 or 201) |
| 2. Record the create | `record ID --evidence create.json --op OP --apply` | Item at `submitted`, `provider_post_id` set |
| 3. List response | `GET /public/v1/posts?startDate=&endDate=` for that day. Save it | `{"posts": [...]}` with `state: "QUEUE"` for the post |
| 4. Caption text | Compare the post's `content` with the manifest caption | Plain text equal to the caption. If Postiz returns HTML such as `<p>...</p>`, `record` reports a caption mismatch: the parser needs a documented conversion before use |
| 5. Network name | Read `integration.providerIdentifier` | `instagram`, `instagram-standalone`, `facebook`, `youtube` or `x`, as in the descriptor |
| 6. Time format | Read `publishDate` | ISO with `Z`, or without a zone for MCP (read as UTC). Within one minute of the manifest time |
| 7. Record the list | `record ID --evidence list.json --apply` | Item at `scheduled_seen` |
| 8. After publication | List again after the post time | `state: "PUBLISHED"` with `releaseURL`; item at `published_seen` |
| 9. `releaseId` | Check whether the list carries `releaseId` at all | The list schema does not document it. If it never appears, the `releaseId: "missing"` mapping only works through `GET /posts/{id}/missing`, and the descriptor needs a note |
| 10. MCP shapes | Repeat 1 and 3 with `integrationSchedulePostTool` and `postsListTool` | Create returns a list (or `{"output": [...]}`) of `{postId, integration, ...}`; a validation failure returns `{"errors": "..."}`; the list returns `{"posts": [...]}` with `platform` instead of `integration` |
| 11. Rate limit | Read your instance's `API_LIMIT`. If you hit a 429, save it with its headers | The docs say 90 an hour (100 on the cloud) on one page and 30 an hour in the OpenAPI block. Note which applies, and whether a 429 carries `Retry-After` |
| 12. Error text | Make one post fail (for example a video the network refuses) and list it | `state: "ERROR"` with `error` text. Add a `pattern` row for any text that should be stricter than `unknown` |

## Buffer

| Check | How | Expected |
|---|---|---|
| 1. Create response | Free plan, one test channel, a personal API key. Run `next --item ID --provider buffer --apply`, then `createPost` with `schedulingType: automatic`, `mode: customScheduled`, `dueAt`, selecting `__typename`, `... on PostActionSuccess { post { id status text dueAt schedulingType channelService } }` and `... on MutationError { message }` | `data.createPost.__typename` is `PostActionSuccess`; `post.status` is `scheduled` |
| 2. Caption text | Compare `post.text` with the manifest caption | Equal after the planner's normalisation. A link shortener or added text shows as a caption mismatch |
| 3. Record the create | `record ID --evidence create.json --op OP --apply` | Item at `submitted_ok` |
| 4. Status spellings | Run the `posts` query with `status`, `schedulingType`, `channelService`, `dueAt`, `error { message }` | The reference page lists no enum values. Confirm `scheduled`, `sending`, `sent`, `error`, `draft`, `needs_approval`, and the X channel's `channelService` (the descriptor assumes `twitter`) |
| 5. Record the list | `record ID --evidence list.json --apply` | Item at `scheduled_seen`; after the post time, `sent` with `schedulingType: automatic` moves it to `published_seen` |
| 6. Notification mode | Schedule one Instagram post with `schedulingType: notification`. After the reminder, list it | `status: "sent"`, `schedulingType: "notification"`; item stays at `submitted` until a platform reading shows it |
| 7. Typed errors | Send an empty `text` | `__typename: "InvalidInputError"` with a `message`. Without `__typename` the planner records `unknown`, so always select it |
| 8. Rate limit | Keep one 429 if you hit it, with headers | Body with `extensions.code: "RATE_LIMIT_EXCEEDED"` and a `retry-after` header in seconds |
| 9. MCP shapes | Repeat 1 and 4 with `create_post` and `list_posts` | The MCP guide names no response fields. The parser accepts a Post object (or `{"post": ...}`) for create, and a list (or `{"posts": [...]}`) of Post objects for list, with the GraphQL field names. If the tool returns other names, the parser refuses; extend it from the saved response |
| 10. Metrics | A day after publication, query `post { metrics { type name value unit } metricsUpdatedAt }` and run `evidence` | Reported values as numbers; every `0` printed as `null` with the reason |

## Metricool (read-only)

| Check | How | Expected |
|---|---|---|
| 1. List wrapper | On a plan with API access, `GET /v2/scheduler/posts?start=&end=&timezone=` for a day with one scheduled post | The spec documents the post (`ScheduledPost`) but not the response wrapper. The parser expects `{"data": [...]}` |
| 2. Network names | Read `providers[].network` | The descriptor assumes `instagram`, `facebook`, `youtube`, `twitter` |
| 3. Statuses | Read `providers[].status` before and after the post time | `PENDING`, then `PUBLISHED` with `publicUrl`. Item at `scheduled_seen`, then `published_seen` |
| 4. Manual publishing | Schedule one post with auto-publish off | Note whether it shows `AWAITING_CONFIRMATION` or `PUBLISHED` without `publicUrl`. Both leave the item at `submitted` |
| 5. Media | Read `media` for a post with a video | One entry per file. An empty list on an item with a render refuses to settle: Metricool's API FAQ says a private media URL is scheduled without media |
| 6. Record | Upload an item through the browser, then `record ID --evidence list.json --apply` | Item moves from `submitted_ok` to the mapped state |
| 7. Metrics | `GET /v2/analytics/posts/instagram?from=&to=&timezone=` and run `evidence` | Rows with `postId`, `publishedAt` and the counts. Check whether a metric the network does not report is `0`, `null` or absent; the descriptor keeps `0` as reported until this is known |

## Manual

| Check | How | Expected |
|---|---|---|
| 1. Hand upload with a time | The owner uploads one test item by hand. Run `record-external ID --caption-readback-file FILE --uploaded-at TIME --reason "<their words>" --apply` | Item at `submitted_ok`; `status` counts it in the 24 h Meta count at that time and not in the session |
| 2. Hand upload without a time | Same without `--uploaded-at` | Item at `submitted_ok`; not counted. Ask the owner for the time whenever the upload was in the last 24 h |

## Browser

No change: `next` without `--provider` and `next --provider browser` print the same steps as before, and `record` takes the caption readback.
