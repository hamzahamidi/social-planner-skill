# Social Planner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an agent skill (`SKILL.md` plus a Python CLI) that validates a posting manifest, audits it against observed platform state, and gates Meta uploads with pacing and caption readback.

**Architecture:** This is a standard library Python package, `social_planner`, behind a thin `planner.py` entry point inside the skill folder. All mutable state lives in an append-only JSONL log next to the manifest and is rebuilt by replay. Reports are pure functions of manifest, observed files and log state, and the CLI only parses arguments and formats output.

**Tech Stack:** Python 3.10+, standard library only (`json`, `zoneinfo`, `hashlib`, `unicodedata`, `argparse`, `unittest`, `subprocess` for `ffprobe`).

**Spec:** `docs/superpowers/specs/2026-12-13-social-planner-design.md`

## Global Constraints

- Python 3.10 or later, no third-party imports anywhere, including tests.
- MIT licence. No credentials, tokens or real channel data in the repo. Fixtures are fictitious.
- No dash punctuation (em or en dash) in docs, `SKILL.md`, or CLI output strings.
- No code comments unless they state an invariant or external contract.
- Platforms: `youtube`, `facebook`, `instagram`, `x`. Meta platforms: `facebook`, `instagram`.
- Kinds: `short`, `reel`, `video`, `post`, `story`.
- Observed statuses: `scheduled`, `published`, `draft`, `failed`. Live = `scheduled` or `published`.
- Default rules: `meta_uploads_per_session` 3, `meta_gap_seconds` 120, `meta_uploads_per_24h` 10, `meta_session_break_minutes` 60, `restriction_codes` `["1390008", "368"]`, `min_posts_per_day` `{}` (off), `stories_per_week` `{"min": 1, "max": 2, "platforms": ["instagram", "facebook"]}`.
- Default duration limits (seconds, warnings only, override under `rules.duration_limits`): youtube short 180, instagram reel 180, facebook reel 90, x video 140, any story 60.
- State-changing commands are dry runs unless `--apply`. Log file: `planner-log.jsonl` beside the manifest.
- Conventional commit subjects, body says why, no Co-Authored-By.

## Review Focus

1. A manifest `scheduled` with an explicit offset different from `timezone`, such as `+00:00` against Europe/Paris, should land on the right local day for gaps. Test in Task 1.
2. An observed list where two captionless rows sit in the same slot as EN and FR items should give `ambiguous`, never a guessed match. Test in Task 4.
3. A readback that differs only by a narrow no-break space before `%` or `:` (French typography) should verify. Test in Task 2.
4. `session end` then `session start` inside 60 minutes should be refused, and a block should survive into the next session. Test in Task 7.
5. A log line that is not valid JSON (hand edit, crash mid-write) should make the CLI fail with the line number, never silently drop state. Test in Task 3.

---

### Task 1: Package skeleton, models and manifest loading

**Files:**
- Create: `skills/social-planner/planner.py`, `skills/social-planner/social_planner/__init__.py`, `social_planner/model.py`, `social_planner/manifest.py`, `social_planner/timeutil.py`
- Create: `tests/__init__.py`, `tests/helpers.py`, `tests/test_manifest.py`, `LICENSE` (MIT, holder "social-planner contributors"), `.gitignore` (`__pycache__/`, `*.pyc`, `planner-log.jsonl`)

**Interfaces:**
- Produces:
  - `model.Item` (frozen dataclass): `id, group, platform, account, kind, render: Path|None, caption: str, title: str|None, language: str|None, scheduled: datetime (aware), link: str|None, replaces: str|None`, property `is_story`, property `is_meta`
  - `model.Rules` (dataclass with the defaults from Global Constraints, plus `duration_limits: dict`)
  - `model.Manifest`: `path: Path, timezone: ZoneInfo, rules: Rules, items: list[Item]`, method `by_id(id) -> Item`
  - `manifest.ManifestError(Exception)` carrying `problems: list[str]`
  - `manifest.load_manifest(path: Path) -> Manifest` raises `ManifestError`
  - `timeutil.parse_local(value: str, tz: ZoneInfo) -> datetime` (naive is read in tz, offset is kept)
  - `timeutil.local_date(dt: datetime, tz: ZoneInfo) -> date`
  - `tests/helpers.py`: `write_manifest(tmpdir, items, **rules) -> Path`, `FakeClock` with `now()` and `advance(seconds)`
  - `planner.py` inserts its own directory on `sys.path` and calls `social_planner.cli.main()`

- [ ] **Step 1:** Write tests in `tests/test_manifest.py`:
  - `test_loads_minimal_manifest`: one item, defaults applied (`account == "main"`, `rules.meta_uploads_per_session == 3`)
  - `test_caption_file_is_read`: `caption_file` relative to the manifest
  - `test_story_flag_sets_kind`: `story: true` gives `is_story`
  - `test_rejects_unknown_platform_and_duplicate_ids`: one `ManifestError` lists both problems
  - `test_offset_kept_and_local_day`: `"2026-12-14T23:30+00:00"` with Europe/Paris gives `local_date == date(2026,12,15)`
  - `test_invalid_date_reported`: `"2026-13-01T19:00"` gives a problem naming the item id
- [ ] **Step 2:** Run `python3 -m unittest tests.test_manifest -v`. Expected: errors on import.
- [ ] **Step 3:** Implement the interfaces. The loader collects every problem before it raises. Unknown keys are problems.
- [ ] **Step 4:** Run the same command. Expected: 6 tests OK.
- [ ] **Step 5:** Commit `feat: load and check the posting manifest`.

### Task 2: Caption normalisation and comparison

**Files:**
- Create: `social_planner/captions.py`, `tests/test_captions.py`

**Interfaces:**
- Produces:
  - `captions.normalise(text: str) -> str`
  - `captions.compare(expected: str, observed: str, platform: str) -> bool` (on `x`, every `https?://\S+` becomes `<url>` on both sides before the comparison)
  - `captions.looks_truncated(text: str) -> bool` (ends with `…`, `...`, `... more`, `…more`, `See more`, `voir plus`, case-insensitive)

- [ ] **Step 1:** Write tests:
  - `test_nbsp_variants_equal`: `"119 %"` matches `"119 %"`, and `"a :"` matches `"a :"`
  - `test_crlf_and_runs_collapse`: `"a\r\n\r\nb  c "` gives `"a\n\nb c"`
  - `test_nfc`: decomposed `"é"` matches `"é"`
  - `test_x_urls_placeholder`: `"see https://t.co/abc"` matches `"see https://youtu.be/x"` on x and not on instagram
  - `test_truncation_markers`: `"text… more"` and `"text..."` are truncated, `"text."` is not
  - `test_single_newlines_kept`: a caption that differs only by a removed newline does not match
- [ ] **Step 2:** Run `python3 -m unittest tests.test_captions -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. Spaces collapse within lines, but newlines stay significant (blank-line runs collapse to one blank line).
- [ ] **Step 4:** Run again. Expected: OK.
- [ ] **Step 5:** Commit `feat: compare captions after normalisation`.

### Task 3: Append-only log and replayed state

**Files:**
- Create: `social_planner/log.py`, `social_planner/state.py`, `tests/test_log.py`

**Interfaces:**
- Produces:
  - `log.log_path(manifest: Manifest) -> Path`
  - `log.LogError(Exception)`
  - `log.read_log(path) -> list[dict]` (missing file gives `[]`; a bad line raises `LogError` naming the line number)
  - `log.append(path, entry: dict, now: datetime) -> dict` (adds `ts` ISO with offset and `version`, writes one line, flushes, fsyncs)
  - `state.State` dataclass: `session: dict|None` (`id, started`), `last_session_meta_upload: datetime|None`, `pending: dict|None` (`item, platform, issued`), `meta_uploads: list[datetime]` (uploads and error records, with session id), `verified: dict[str, dict]` (item id to `{platform_id, ts}`), `platform_ids: dict[str, list[str]]`, `blocks: list[dict]` (`kind`: `restriction` or `caption-mismatch`, `item`, `code`, `ts`), `last_audit: dict|None`
  - `state.replay(entries: list[dict]) -> State`
  - Entry shapes (field `cmd`): `session-start`, `session-end`, `next` (`item`, `platform`), `record` (`item`, `result`, `platform_id?`, `code?`, `matched?`), `unblock` (`reason`), `audit` (`summary`, `live_matches: {item: platform_id|null}`), `drafts` (`summary`)

- [ ] **Step 1:** Write tests:
  - `test_append_then_read_roundtrip`
  - `test_bad_line_reports_line_number`: write two good lines and a third `{oops`, expect a `LogError` message containing `line 3` (Review Focus 5)
  - `test_replay_verified_and_block`: a `record` uploaded with `matched: true` verifies, and a `record` error with code `1390008` adds a restriction block
  - `test_unblock_clears_all_blocks_of_kind_given_or_all`
  - `test_caption_fixed_record_verifies_and_clears_mismatch`
- [ ] **Step 2:** Run `python3 -m unittest tests.test_log -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. `replay` is the only place that interprets entries. `unblock` takes an optional `kind` and clears all blocks when it is absent.
- [ ] **Step 4:** Run again. Expected: OK.
- [ ] **Step 5:** Commit `feat: keep planner state in an append-only log`.

### Task 4: Observed files and matching

**Files:**
- Create: `social_planner/observed.py`, `social_planner/match.py`, `tests/test_match.py`

**Interfaces:**
- Consumes: `Manifest`, `Item`, `captions.compare`, `captions.looks_truncated`, `State.platform_ids`
- Produces:
  - `observed.ObservedItem` dataclass: `platform, account, platform_id|None, status, kind|None, scheduled: datetime|None, caption: str, caption_complete: bool, duration_s: float|None, has_link_sticker: bool`, property `live`
  - `observed.Reading` dataclass: `platform, account, read_at, source, range_from: date|None, range_to: date|None, items: list[ObservedItem]`
  - `observed.load_reading(path, tz) -> Reading` (raises `ManifestError`-style `ObservedError` listing problems)
  - `match.Match` dataclass: `item: Item|None, observed: ObservedItem|None, how: str` (`id`, `caption`, `duration`, `ambiguous`, `missing`, `unplanned`), `caption_ok: bool|None` (None when truncated)
  - `match.match(manifest, readings: list[Reading], state: State, durations: dict[str, float]) -> list[Match]`. Only live observed items are matched. Drafts and failed rows are handled by the callers.

- [ ] **Step 1:** Write tests (fixtures built in code, with EN and FR items in the same 19:00 slot on instagram):
  - `test_match_by_recorded_platform_id`
  - `test_match_by_slot_and_caption_picks_right_language`
  - `test_duration_fallback_when_caption_empty`: one EN item at 16.5 s, one FR at 21.0 s, observed captionless at 21.0 gives FR with `how == "duration"` and `caption_ok is False`
  - `test_two_captionless_in_slot_without_durations_is_ambiguous` (Review Focus 2)
  - `test_truncated_caption_gives_caption_ok_none`
  - `test_unmatched_live_is_unplanned_and_unmatched_item_is_missing`, but an item outside every reading's range or platform is not reported as missing
- [ ] **Step 2:** Run `python3 -m unittest tests.test_match -v`. Expected: FAIL.
- [ ] **Step 3:** Implement the four passes in the spec's order, removing matched pairs after each pass. Slot = same platform, account, and scheduled minute.
- [ ] **Step 4:** Run again. Expected: OK.
- [ ] **Step 5:** Commit `feat: match planned posts to what platforms show`.

### Task 5: Media probe and validate

**Files:**
- Create: `social_planner/media.py`, `social_planner/validate.py`, `tests/test_validate.py`, `tests/test_ffprobe_live.py`

**Interfaces:**
- Consumes: `Manifest`, `State.verified`
- Produces:
  - `media.Probe` dataclass: `duration_s: float, size_bytes: int, video_codec: str|None, width: int|None, height: int|None`
  - `media.ProbeRunner = Callable[[Path], Probe]`, and `media.ffprobe(path) -> Probe` (raises `MediaError` when `ffprobe` is missing or the file is unreadable)
  - `media.sha256(path) -> str`
  - `validate.Finding` dataclass: `level` (`error` or `warning`), `item: str|None`, `message: str`
  - `validate.validate(manifest, state, now: datetime, probe: ProbeRunner) -> list[Finding]`
- Checks: missing render (error); probe failure (error); zero duration or size (error); no video stream (error); duration over the limit for platform and kind (warning); empty caption (error, unless kind is `story`); `link` set and missing from the caption on a non-story item (warning); past `scheduled` on an item not in `state.verified` (error); same SHA-256 on the same platform and account under two ids (error).

- [ ] **Step 1:** Write tests with a fake probe and small temp files standing in for renders:
  - `test_clean_manifest_has_no_findings`
  - `test_missing_render_and_empty_caption`
  - `test_past_date_error_only_when_unverified`
  - `test_duplicate_hash_same_platform_is_error_cross_platform_is_not`
  - `test_duration_over_facebook_reel_limit_warns` (91 s gives a warning, 90 s gives none)
  - `test_live_ffprobe` in `test_ffprobe_live.py`: skipped when `shutil.which("ffprobe")` is None. Otherwise it generates a 1 s clip with `ffmpeg -f lavfi -i color=c=black:s=64x64:d=1` into a temp dir, and `duration_s` lands between 0.9 and 1.1 with codec `h264`. It is also skipped when `ffmpeg` is missing.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_validate tests.test_ffprobe_live -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. `ffprobe` call: `ffprobe -v error -show_entries format=duration,size:stream=codec_type,codec_name,width,height -of json PATH`.
- [ ] **Step 4:** Run again. Expected: OK, or the live test skipped.
- [ ] **Step 5:** Commit `feat: validate renders, captions, dates and duplicates`.

### Task 6: Audit, drafts and stories reports

**Files:**
- Create: `social_planner/audit.py`, `social_planner/drafts.py`, `social_planner/stories.py`, `tests/test_reports.py`

**Interfaces:**
- Consumes: `match.match`, `Reading`, `State`, `timeutil.local_date`
- Produces:
  - `audit.AuditReport` dataclass: `matches: list[Match]`, `missing: list[Item]`, `caption_problems: list[Match]` (`caption_ok` False or None), `ambiguous: list[Match]`, `unplanned: list[ObservedItem]`, `ghosts: list[ObservedItem]` (status failed), `thin_days: list[tuple[str, date, int, int]]` (platform, day, live count, minimum), `story_weeks: list[StoryWeek]`, method `live_matches() -> dict[str, str|None]`, method `summary() -> dict` (counts only)
  - `audit.run_audit(manifest, readings, state, durations) -> AuditReport`
  - `drafts.DraftLine` dataclass: `draft: ObservedItem, replacement: Item|None, replacement_platform_id: str|None, delete: bool, reason: str`
  - `drafts.run_drafts(manifest, readings, state, report: AuditReport) -> list[DraftLine]`
  - `stories.StoryWeek` dataclass: `platform, iso_year, iso_week, live: int, planned: int, status` (`ok`, `below`, `above`), `manual: list[str]` (item ids with link)
  - `stories.story_weeks(manifest, readings, now) -> list[StoryWeek]` covers weeks from the current one to the last scheduled item

- [ ] **Step 1:** Write tests:
  - `test_thin_day_counts_live_only`: a ghost (failed) on 18 Dec does not count, so 18 Dec is thin when the minimum is 1. A day outside the reading range is not reported.
  - `test_caption_problems_listed`
  - `test_draft_deleted_only_when_replacement_verified_and_live`: three drafts, one with a verified and live replacement (delete True), one verified but not live (False, with the reason "replacement not live"), one unverified (False, with the reason "replacement not verified")
  - `test_draft_matched_by_old_platform_id_via_replaces`: an item with `replaces: "old-id"` and a draft whose recorded platform id belongs to `old-id`
  - `test_story_weeks_below_and_manual_link`
- [ ] **Step 2:** Run `python3 -m unittest tests.test_reports -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. Drafts match manifest items by recorded platform id first, then by platform, account and normalised caption.
- [ ] **Step 4:** Run again. Expected: OK.
- [ ] **Step 5:** Commit `feat: report gaps, caption problems, drafts and stories`.

### Task 7: Upload gate

**Files:**
- Create: `social_planner/gate.py`, `tests/test_gate.py`

**Interfaces:**
- Consumes: `State`, `Manifest`, `captions.compare`, `captions.looks_truncated`
- Produces:
  - `gate.Refusal(Exception)` with `reason: str`
  - `gate.session_start(state, rules, now) -> dict` (entry), `gate.session_end(state, now) -> dict`
  - `gate.next_item(manifest, state, now, platform: str|None) -> dict` (a `next` entry plus `instructions: list[str]`), or raises `Refusal`
  - `gate.record(manifest, state, item_id, result, now, readback: str|None, platform_id: str|None, code: str|None, message: str|None, owner_approved: bool) -> dict` (an entry with `matched`, and `block` when one is set), or raises `Refusal`
  - `gate.unblock(state, reason, kind: str|None) -> dict`
- Rules exactly as in the spec's Gatekeeper section. Refusal reasons are fixed strings: `no open session`, `item {id} is still pending`, `session cap of {n} Meta uploads reached`, `wait {s} s after the last Meta upload`, `24 h cap of {n} Meta uploads reached`, `blocked: {kind} on {item}`, `next session allowed at {time}`, `nothing left to upload`.
- `record` refuses `uploaded` without a readback, refuses a truncated readback, refuses an item that is not pending (`caption-fixed` and `draft-deleted` excepted), and refuses `draft-deleted` without `owner_approved`.
- `next_item` skips items that are verified, or live with `caption_ok` in `state.last_audit`. The candidate set is filtered by `platform`. Meta caps apply only when the candidate is Meta. A caption-mismatch block stops every platform, and a restriction block stops Meta only.

- [ ] **Step 1:** Write tests with `FakeClock`:
  - `test_three_per_session_then_refused`
  - `test_gap_120_seconds` (at 119 s refused, at 120 s allowed)
  - `test_24h_cap_counts_errors_across_sessions`
  - `test_session_break_60_minutes_and_block_survives` (Review Focus 4)
  - `test_restriction_blocks_meta_not_youtube`
  - `test_mismatch_blocks_all_then_caption_fixed_clears`
  - `test_pending_must_be_recorded_before_next`
  - `test_draft_deleted_needs_owner_approved`
  - `test_youtube_title_and_description_readback`: for an item with `title`, the readback must be passed as `title\n\ndescription`. The CLI joins `--title-readback` and `--caption-readback`.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_gate -v`. Expected: FAIL.
- [ ] **Step 3:** Implement as pure functions over `State`. The caller replays and appends.
- [ ] **Step 4:** Run again. Expected: OK.
- [ ] **Step 5:** Commit `feat: gate uploads with pacing and caption readback`.

### Task 8: CLI

**Files:**
- Create: `social_planner/cli.py`, `social_planner/render.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: everything above
- Produces: `cli.main(argv: list[str]|None = None, clock=None, probe=None) -> int`. Exit codes: 0 ok, 1 findings or refusal, 2 usage or input error. `render.text(obj) -> str` for each report type.
- Commands and flags exactly as in the spec's Commands table, plus `record --title-readback` and `unblock --kind`. Global: `--manifest` (default `./manifest.json`), `--json`, `--apply`. Durations for matching come from probing renders (`--no-probe` skips this).
- A dry run prints `DRY RUN: would write` followed by the entry JSON, and exits 0 or 1 like the real run would.

- [ ] **Step 1:** Write tests that call `main([...])` with a temp manifest, a fake probe and a fake clock, capturing stdout:
  - `test_validate_exit_codes`
  - `test_dry_run_writes_nothing_apply_writes_one_line`
  - `test_full_upload_loop`: session start, next, record matched, then next refused after 3
  - `test_audit_json_output_has_summary_keys` (`missing`, `thin_days`, `caption_problems`, `ambiguous`, `ghosts`, `unplanned`, `story_weeks`)
  - `test_drafts_text_lists_replacement`
- [ ] **Step 2:** Run `python3 -m unittest tests.test_cli -v`. Expected: FAIL.
- [ ] **Step 3:** Implement with `argparse` subcommands.
- [ ] **Step 4:** Run the whole suite with `python3 -m unittest -v`. Expected: all OK.
- [ ] **Step 5:** Commit `feat: add the planner command line`.

### Task 9: Skill, examples and README

**Files:**
- Create: `skills/social-planner/SKILL.md`, `examples/manifest.json`, `examples/renders/README.md` (states that renders are not shipped and validate reports them missing), `examples/observed/{youtube,facebook,instagram,x}.json`, `README.md`, `tests/test_examples.py`

**Interfaces:**
- Consumes: the CLI.
- `SKILL.md` frontmatter: `name: social-planner`, and a `description` that starts "Use when" and covers auditing or planning a posting calendar across Facebook, Instagram, YouTube and X, scheduling reels or Shorts through a browser, checking captions, cleaning drafts, or planning Stories. The body covers the agent rules from the spec's "What SKILL.md tells the agent" section, the observed JSON shape, and the exact command sequence. It names no browser plugin. Use `superpowers:writing-skills` while writing it.
- The examples are fictitious: a channel "Example Tides", accounts `main`, captions about tide tables, two languages (en, fr), 10 days, one thin day, one ghost, one captionless item, one stale draft with a verified replacement in a sample log `examples/planner-log.sample.jsonl`, and one week without a Story.
- README: what it does (with the five failures as motivation, stated generically), install for Claude Code and Codex (copy or symlink commands), requirements (Python 3.10+, `ffprobe` from FFmpeg for `validate`), a quick start against `examples/`, command reference, safety rules, Buffer as a later phase, licence.

- [ ] **Step 1:** Write `tests/test_examples.py`: `test_example_manifest_loads`, and `test_example_audit_finds_planted_problems`, which runs `main(["--manifest", "examples/manifest.json", "audit", ...observed, "--json", "--no-probe"])` with the sample log copied to a temp dir and asserts exactly one thin day, one ghost, one caption problem, one draft to delete and one story week below the minimum.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_examples -v`. Expected: FAIL.
- [ ] **Step 3:** Write the examples, `SKILL.md` and README.
- [ ] **Step 4:** Run `python3 -m unittest -v`, and run `python3 skills/social-planner/planner.py --manifest examples/manifest.json audit examples/observed/*.json --no-probe` by hand. Expected: tests OK and a readable report. Grep docs for em and en dash characters (U+2014, U+2013), and expect no hits.
- [ ] **Step 5:** Commit `docs: add skill instructions, examples and README`.
