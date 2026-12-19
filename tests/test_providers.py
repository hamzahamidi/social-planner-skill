import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from social_planner import providers
from social_planner.cli import EFFECTS, main
from social_planner.lifecycle import NEXT_STEP
from social_planner.log import read_log
from social_planner.media import Probe
from tests.helpers import FakeClock, isolate_home, item, op_of, write_manifest

FIXTURES = Path(__file__).parent / "fixtures" / "providers"


def probe(path):
    return Probe(duration_s=20.0, size_bytes=100, video_codec="h264", width=1080, height=1920)


class DescriptorTests(unittest.TestCase):
    def test_shipped_descriptors_pass_the_schema(self):
        self.assertEqual(providers.names(), ["browser", "buffer", "manual", "metricool", "postiz"])
        for name in providers.names():
            desc = providers.get(name)
            self.assertEqual(providers.check(desc), desc)
            for limit in desc["rate_limits"]:
                self.assertTrue(limit["source"].startswith("https://"), name)
                self.assertEqual(limit["read"], "2026-12-19")

    def test_schema_refuses_a_bad_descriptor(self):
        good = json.loads(json.dumps(providers.get("postiz")))
        for change, words in (
            (lambda d: d.pop("errors"), "missing errors"),
            (lambda d: d.update(capabilities=["schedule", "teleport"]), "unknown capability"),
            (lambda d: d["statuses"].update(QUEUE="queued"), "must map to one of"),
            (lambda d: d["operations"]["delete"].update(evidence="delete"), "names its evidence"),
            (lambda d: d["errors"].append({"http": "418", "class": "teapot", "outcome": "none", "source": "x"}),
             "class, an outcome and a source"),
            (lambda d: d["rate_limits"].append({"requirement": "postiz.api.creates_hour", "source": "x"}),
             "date it was read"),
            (lambda d: d["rate_limits"].append({"requirement": "nope", "source": "x", "read": "2026-12-19"}),
             "not in the requirements registry"),
        ):
            raw = json.loads(json.dumps(good))
            change(raw)
            with self.assertRaises(providers.ProviderError) as caught:
                providers.check(raw)
            self.assertIn(words, str(caught.exception))

    def test_read_only_provider_cannot_schedule(self):
        raw = json.loads(json.dumps(providers.get("metricool")))
        raw["capabilities"].append("schedule")
        raw["operations"]["schedule"] = {}
        with self.assertRaises(providers.ProviderError):
            providers.check(raw)

    def test_new_commands_declare_their_effect(self):
        self.assertEqual(EFFECTS["providers"], "read")
        self.assertEqual(EFFECTS["evidence"], "read")
        self.assertEqual(EFFECTS["record-external"], "write")


class ProviderCliBase(unittest.TestCase):
    def setUp(self):
        self.home = isolate_home(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        for n in range(4):
            (self.dir / f"r{n}.mp4").write_bytes(bytes([n]))
        self.items = [item(f"ig{n}", render=f"r{n}.mp4", scheduled=f"2026-12-{15 + n}T19:00", caption=f"Caption {n}")
                      for n in range(3)]
        self.items.append(item("yt0", platform="youtube", render="r3.mp4", scheduled="2026-12-15T19:00",
                               caption="Caption 0"))
        self.manifest = write_manifest(self.dir, self.items)
        self.clock = FakeClock()
        self.log = self.dir / "planner-log.jsonl"

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        if not self.log.exists() and "--apply" in args:
            args = (*args, "--new-log")
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(self.manifest), *args], clock=self.clock, probe=probe)
        return code, out.getvalue(), err.getvalue()

    def fixture(self, folder, name, **changes):
        data = json.loads((FIXTURES / folder / name).read_text(encoding="utf-8"))
        data.update(changes)
        path = self.dir / f"{folder}-{name}"
        path.write_text(json.dumps(data), encoding="utf-8")
        return str(path)

    def reserve(self, provider, item_id="ig0"):
        self.run_cli("--apply", "session", "start")
        code, out, _ = self.run_cli("--apply", "next", "--item", item_id, "--provider", provider)
        self.assertEqual(code, 0, out)
        return op_of(out)

    def state_of(self, item_id):
        return json.loads(self.run_cli("status", "--json")[1])["states"][item_id]

    def blocks(self):
        return [b["kind"] for b in json.loads(self.run_cli("status", "--json")[1])["blocks"]]

    def submit(self, provider, fixture="create-ok.json", item_id="ig0"):
        op = self.reserve(provider, item_id)
        self.clock.advance(360)
        return self.run_cli("--apply", "record", item_id, "--evidence", self.fixture(provider, fixture), "--op", op)


class NextProviderTests(ProviderCliBase):
    def test_without_provider_next_output_has_no_operation(self):
        self.run_cli("--apply", "session", "start")
        code, out, _ = self.run_cli("--apply", "--json", "next", "--item", "ig0")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertNotIn("operation", data)
        self.assertNotIn("provider", data["entry"])

    def test_next_with_provider_prints_the_operation(self):
        self.run_cli("--apply", "session", "start")
        code, out, _ = self.run_cli("--apply", "--json", "next", "--item", "ig0", "--provider", "postiz")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        op = data["operation"]
        self.assertEqual(op["provider"], "postiz")
        self.assertEqual(op["capability"], "schedule")
        self.assertEqual(op["op"], data["entry"]["op"])
        self.assertEqual(op["payload"]["caption"], "Caption 0")
        self.assertEqual(op["call"]["mcp_tool"], "integrationSchedulePostTool")
        self.assertIn("record ig0 --evidence FILE --op", " ".join(op["steps"]))
        self.assertEqual(read_log(self.log)[-1]["provider"], "postiz")

    def test_browser_provider_keeps_todays_steps(self):
        self.run_cli("--apply", "session", "start")
        code, out, _ = self.run_cli("--apply", "--json", "next", "--item", "ig0", "--provider", "browser")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["operation"]["verification"], "platform-readback")
        self.assertIn("Paste the caption exactly as given.", data["instructions"])

    def test_read_only_provider_is_refused(self):
        self.run_cli("--apply", "session", "start")
        code, out, _ = self.run_cli("--apply", "next", "--item", "ig0", "--provider", "metricool")
        self.assertEqual(code, 1)
        self.assertIn("Metricool cannot schedule", out)

    def test_unknown_provider_is_an_argument_error(self):
        with self.assertRaises(SystemExit):
            self.run_cli("next", "--provider", "hootsuite")

    def test_restriction_refuses_every_provider(self):
        for provider in ("postiz", "buffer", "manual", "browser"):
            with self.subTest(provider=provider):
                self.log.unlink(missing_ok=True)
                shutil.rmtree(self.home / "ledgers", ignore_errors=True)
                op = self.reserve("browser")
                self.run_cli("--apply", "record", "ig0", "--result", "error", "--error-code", "1390008", "--op", op)
                self.assertIn("restriction", self.blocks())
                self.clock.advance(300)
                code, out, _ = self.run_cli("--apply", "next", "--item", "ig1", "--provider", provider)
                self.assertEqual(code, 1, out)
                self.assertIn("blocked: restriction", out)

    def test_auth_and_unknown_blocks_refuse_a_provider(self):
        op = self.reserve("browser")
        self.run_cli("--apply", "record", "ig0", "--result", "error", "--message", "spinner", "--op", op)
        self.assertIn("unknown", self.blocks())
        self.clock.advance(300)
        code, out, _ = self.run_cli("--apply", "next", "--item", "ig1", "--provider", "postiz")
        self.assertEqual(code, 1)
        self.assertIn("blocked: the error on ig0", out)

    def test_switching_provider_shares_the_session_cap(self):
        self.run_cli("--apply", "session", "start")
        for n, provider in enumerate(("browser", "postiz", "buffer")):
            code, out, _ = self.run_cli("--apply", "next", "--item", f"ig{n}", "--provider", provider)
            self.assertEqual(code, 0, out)
            op = op_of(out)
            self.clock.advance(60)
            if provider == "browser":
                self.run_cli("--apply", "record", "ig0", "--result", "uploaded", "--caption-readback", "Caption 0",
                             "--op", op)
            else:
                data = json.loads((FIXTURES / provider / "create-ok.json").read_text())
                data["read_at"] = self.clock.now().isoformat()
                if provider == "buffer":
                    data["response"]["data"]["createPost"]["post"]["text"] = f"Caption {n}"
                    data["response"]["data"]["createPost"]["post"]["dueAt"] = f"2026-12-{15 + n}T18:00:00Z"
                path = self.dir / f"c{n}.json"
                path.write_text(json.dumps(data))
                code, out, _ = self.run_cli("--apply", "record", f"ig{n}", "--evidence", str(path), "--op", op)
                self.assertEqual(code, 0, out)
            self.clock.advance(120)
        status = json.loads(self.run_cli("status", "--json")[1])
        self.assertEqual(status["session_meta_uploads"], 3)
        code, out, _ = self.run_cli("--apply", "next", "--item", "yt0", "--provider", "postiz")
        self.assertEqual(code, 0, out)

    def test_rate_limit_waits_for_retry_after(self):
        code, out, _ = self.submit("postiz", "create-429.json")
        self.assertEqual(code, 1, out)
        self.assertIn("wait 3600 s", out)
        self.clock.advance(120)
        code, out, _ = self.run_cli("--apply", "next", "--item", "ig1", "--provider", "postiz")
        self.assertEqual(code, 1)
        self.assertIn("rate limit until", out)
        self.clock.advance(3600)
        self.run_cli("--apply", "session", "end")
        self.clock.advance(3600)
        self.run_cli("--apply", "session", "start")
        code, out, _ = self.run_cli("--apply", "next", "--item", "ig1", "--provider", "postiz")
        self.assertEqual(code, 0, out)


class PostizTests(ProviderCliBase):
    def test_saved_post_list_settles_at_scheduled_seen(self):
        code, out, _ = self.submit("postiz")
        self.assertEqual(code, 0, out)
        self.assertIn("caption not checked yet", out)
        self.assertEqual(self.state_of("ig0"), "submitted")
        entry = read_log(self.log)[-1]
        self.assertEqual(entry["provider_post_id"], "post-123")
        self.assertNotIn("platform_id", entry)
        self.clock.advance(1500)
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("postiz", "list-queue.json"))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state_of("ig0"), "scheduled_seen")

    def test_mcp_shapes_settle_the_same_way(self):
        code, out, _ = self.submit("postiz", "create-mcp-ok.json")
        self.assertEqual(code, 0, out)
        self.clock.advance(1500)
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("postiz", "list-mcp.json"))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state_of("ig0"), "scheduled_seen")

    def test_create_5xx_is_unknown_and_blocks_the_login(self):
        code, out, _ = self.submit("postiz", "create-503.json")
        self.assertEqual(code, 1)
        entry = read_log(self.log)[-1]
        self.assertEqual((entry["result"], entry["class"], entry["outcome"]), ("error", "unknown", "unknown"))
        self.assertTrue(entry["counts"])
        self.assertEqual(self.state_of("ig0"), "unknown")
        self.assertIn("unknown", self.blocks())

    def test_mcp_validation_error_saved_nothing(self):
        code, out, _ = self.submit("postiz", "create-mcp-errors.json")
        self.assertEqual(code, 1)
        entry = read_log(self.log)[-1]
        self.assertEqual((entry["class"], entry["outcome"]), ("composer-refused", "none"))
        self.assertFalse(entry["counts"])
        self.assertEqual(self.state_of("ig0"), "refused")
        self.assertEqual(self.blocks(), [])

    def test_restriction_on_the_login_refuses_a_postiz_operation(self):
        self.submit("postiz")
        self.clock.advance(1500)
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence",
                                    self.fixture("postiz", "list-error-blocked.json"))
        self.assertEqual(code, 1)
        self.assertEqual(self.state_of("ig0"), "failed")
        self.assertIn("restriction", self.blocks())
        code, out, _ = self.run_cli("--apply", "next", "--item", "ig1", "--provider", "postiz")
        self.assertEqual(code, 1)
        self.assertIn("blocked: restriction", out)
        code, out, _ = self.run_cli("--apply", "next", "--item", "ig1")
        self.assertEqual(code, 1, "a restriction found through a provider also blocks the browser path")

    def test_release_id_missing_is_unknown(self):
        self.submit("postiz")
        self.clock.advance(1500)
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence",
                                    self.fixture("postiz", "list-release-missing.json"))
        self.assertEqual(code, 1)
        self.assertEqual(self.state_of("ig0"), "unknown")

    def test_published_and_error_states(self):
        for name, expected in (("list-published.json", "published_seen"), ("list-error.json", "failed")):
            with self.subTest(name=name):
                self.log.unlink(missing_ok=True)
                shutil.rmtree(self.home / "ledgers", ignore_errors=True)
                self.clock = FakeClock()
                self.submit("postiz")
                self.clock.advance(1500)
                self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("postiz", name))
                self.assertEqual(self.state_of("ig0"), expected)

    def test_draft_settles_nothing(self):
        self.submit("postiz")
        self.clock.advance(1500)
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("postiz", "list-draft.json"))
        self.assertEqual(code, 1)
        self.assertIn("not scheduled", out)
        self.assertEqual(self.state_of("ig0"), "submitted")

    def test_unknown_state_is_a_clear_error(self):
        self.submit("postiz")
        self.clock.advance(1500)
        code, _, err = self.run_cli("--apply", "record", "ig0", "--evidence",
                                    self.fixture("postiz", "list-bad-state.json"))
        self.assertEqual(code, 2)
        self.assertIn("state 'SCHEDULED'", err)
        self.assertEqual(self.state_of("ig0"), "submitted")

    def test_failed_read_changes_nothing(self):
        self.submit("postiz")
        self.clock.advance(1500)
        before = len(read_log(self.log))
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("postiz", "list-503.json"))
        self.assertEqual(code, 1)
        self.assertIn("call it again later", out)
        self.assertEqual(self.state_of("ig0"), "submitted")
        self.assertEqual([e["cmd"] for e in read_log(self.log)[before:]], ["refused"])

    def test_wrong_op_or_provider_is_refused(self):
        op = self.reserve("postiz")
        self.clock.advance(360)
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("postiz", "create-ok.json"),
                                    "--op", "000000000000")
        self.assertEqual(code, 1)
        self.assertIn("does not match the reservation", out)
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("buffer", "create-ok.json"),
                                    "--op", op)
        self.assertEqual(code, 1)
        self.assertIn("reserved ig0 for postiz, not buffer", out)
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("postiz", "create-ok.json"),
                                    "--op", op, "--provider", "buffer")
        self.assertEqual(code, 1)
        self.assertIn("does not match the evidence file", out)
        self.assertEqual(self.state_of("ig0"), "reserved")

    def test_browser_reservation_refuses_provider_evidence(self):
        op = self.reserve("browser")
        self.clock.advance(360)
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("postiz", "create-ok.json"),
                                    "--op", op)
        self.assertEqual(code, 1)
        self.assertIn("reserved ig0 for browser, not postiz", out)

    def test_old_evidence_and_list_before_create_are_refused(self):
        op = self.reserve("postiz")
        self.clock.advance(360)
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("postiz", "list-queue.json"),
                                    "--op", op)
        self.assertEqual(code, 1)
        self.assertIn("bring the Postiz create response first", out)
        stale = self.fixture("postiz", "create-ok.json", read_at="2026-12-14T09:00:00+01:00")
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", stale, "--op", op)
        self.assertEqual(code, 1)
        self.assertIn("before ig0 reached its current state", out)

    def test_malformed_envelope_lists_its_problems(self):
        path = self.dir / "bad.json"
        path.write_text(json.dumps({"provider": "postiz", "call": "create", "via": "api", "response": []}))
        op = self.reserve("postiz")
        code, _, err = self.run_cli("--apply", "record", "ig0", "--evidence", str(path), "--op", op)
        self.assertEqual(code, 2)
        self.assertIn("needs http_status", err)
        self.assertIn("read_at", err)

    def test_create_without_documented_shape_is_strict(self):
        op = self.reserve("postiz")
        self.clock.advance(360)
        path = self.fixture("postiz", "create-ok.json", response={"id": "post-123"})
        code, _, err = self.run_cli("--apply", "record", "ig0", "--evidence", path, "--op", op)
        self.assertEqual(code, 2)
        self.assertIn("--outcome unknown", err)
        self.assertEqual(self.state_of("ig0"), "reserved")

    def test_provider_held_item_is_not_gone_when_the_platform_does_not_show_it(self):
        self.submit("postiz")
        self.clock.advance(1500)
        self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("postiz", "list-queue.json"))
        reading = {"platform": "instagram", "account": "main", "read_at": self.clock.now().isoformat(),
                   "source": "test", "complete": True, "range": {"from": "2026-12-15", "to": "2026-12-15"}, "items": []}
        path = self.dir / "ig.json"
        path.write_text(json.dumps(reading))
        self.run_cli("--apply", "audit", str(path))
        self.assertEqual(self.state_of("ig0"), "scheduled_seen")

    def test_non_meta_item_through_postiz(self):
        self.run_cli("--apply", "session", "start")
        code, out, _ = self.run_cli("--apply", "next", "--item", "yt0", "--provider", "postiz")
        self.assertEqual(code, 0, out)
        self.clock.advance(360)
        code, out, _ = self.run_cli("--apply", "record", "yt0", "--evidence", self.fixture("postiz", "create-503.json"),
                                    "--op", op_of(out))
        self.assertEqual(code, 1)
        self.assertEqual(self.state_of("yt0"), "unknown")
        self.assertEqual(self.blocks(), [])


class FollowUpTests(ProviderCliBase):
    def shifted(self, folder, name, path, value):
        data = json.loads((FIXTURES / folder / name).read_text(encoding="utf-8"))
        target = data["response"]
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        out = self.dir / f"shifted-{folder}-{name}"
        out.write_text(json.dumps(data), encoding="utf-8")
        return str(out)

    def test_list_with_another_time_is_a_mismatch(self):
        self.submit("postiz")
        self.clock.advance(1500)
        path = self.shifted("postiz", "list-queue.json", ("posts", 0, "publishDate"), "2026-12-15T19:00:00.000Z")
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", path)
        self.assertEqual(code, 1)
        self.assertIn("SCHEDULE MISMATCH", out)
        self.assertEqual(self.state_of("ig0"), "caption_mismatch")
        self.assertIn("caption-mismatch", self.blocks())

    def test_buffer_create_with_another_time_is_a_mismatch(self):
        op = self.reserve("buffer")
        self.clock.advance(360)
        path = self.shifted("buffer", "create-ok.json", ("data", "createPost", "post", "dueAt"), "2026-12-15T19:00:00Z")
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", path, "--op", op)
        self.assertEqual(code, 1)
        self.assertIn("SCHEDULE MISMATCH", out)
        self.assertEqual(self.state_of("ig0"), "caption_mismatch")

    def test_buffer_create_that_is_not_scheduled_is_not_verified(self):
        for status in ("draft", "needs_approval"):
            with self.subTest(status=status):
                self.log.unlink(missing_ok=True)
                shutil.rmtree(self.home / "ledgers", ignore_errors=True)
                self.clock = FakeClock()
                op = self.reserve("buffer")
                self.clock.advance(360)
                path = self.shifted("buffer", "create-ok.json", ("data", "createPost", "post", "status"), status)
                code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", path, "--op", op)
                self.assertEqual(code, 0, out)
                self.assertIn(f"not scheduled yet ({status})", out)
                self.assertEqual(self.state_of("ig0"), "submitted")

    def test_buffer_mcp_create(self):
        code, out, _ = self.submit("buffer", "create-mcp-ok.json")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state_of("ig0"), "submitted_ok")

    def test_provider_list_never_lowers_a_state(self):
        self.submit("buffer")
        self.clock.advance(1500)
        self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("buffer", "list-sent-automatic.json"))
        self.assertEqual(self.state_of("ig0"), "published_seen")
        self.clock.advance(60)
        path = self.fixture("buffer", "list-sent-notification.json", read_at=self.clock.now().isoformat())
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", path)
        self.assertEqual(code, 1)
        self.assertIn("already published_seen", out)
        self.assertEqual(self.state_of("ig0"), "published_seen")

    def test_submitted_needs_attention(self):
        self.submit("postiz")
        code, out, _ = self.run_cli("status", "--json")
        self.assertEqual(code, 1)
        self.assertIn({"item": "ig0", "state": "submitted", "next_step": NEXT_STEP["submitted"]},
                      json.loads(out)["attention"])

    def test_provider_held_item_is_gone_once_its_time_has_passed(self):
        self.submit("postiz")
        self.clock.advance(1500)
        self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("postiz", "list-queue.json"))
        self.clock.current = self.clock.current.replace(day=15, hour=21)
        reading = {"platform": "instagram", "account": "main", "read_at": self.clock.now().isoformat(),
                   "source": "test", "complete": True, "range": {"from": "2026-12-15", "to": "2026-12-15"}, "items": []}
        path = self.dir / "ig.json"
        path.write_text(json.dumps(reading))
        self.run_cli("--apply", "audit", str(path))
        self.assertEqual(self.state_of("ig0"), "gone")


class BufferTests(ProviderCliBase):
    def test_create_with_matching_text_is_submitted_ok_and_list_settles_it(self):
        code, out, _ = self.submit("buffer")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state_of("ig0"), "submitted_ok")
        self.clock.advance(1500)
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("buffer", "list-scheduled.json"))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state_of("ig0"), "scheduled_seen")

    def test_create_with_different_text_blocks(self):
        code, out, _ = self.submit("buffer", "create-caption-differs.json")
        self.assertEqual(code, 1)
        self.assertIn("CAPTION MISMATCH", out)
        self.assertEqual(self.state_of("ig0"), "caption_mismatch")

    def test_create_5xx_is_unknown(self):
        code, out, _ = self.submit("buffer", "create-502.json")
        self.assertEqual(code, 1)
        entry = read_log(self.log)[-1]
        self.assertEqual((entry["class"], entry["outcome"]), ("unknown", "unknown"))
        self.assertEqual(self.state_of("ig0"), "unknown")

    def test_typed_and_untyped_mutation_errors(self):
        for name, expected in (("create-invalid-input-typed.json", ("composer-refused", "none")),
                               ("create-invalid-input.json", ("unknown", "unknown")),
                               ("create-unauthorized.json", ("auth", "none")),
                               ("create-429.json", ("rate-limit", "none"))):
            with self.subTest(name=name):
                self.log.unlink(missing_ok=True)
                shutil.rmtree(self.home / "ledgers", ignore_errors=True)
                self.clock = FakeClock()
                self.submit("buffer", name)
                entry = read_log(self.log)[-1]
                self.assertEqual((entry["class"], entry["outcome"]), expected)
        self.assertEqual(read_log(self.log)[-1]["retry_after"], 753)

    def test_sent_notification_is_submitted_not_published(self):
        self.submit("buffer")
        self.clock.advance(1500)
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence",
                                    self.fixture("buffer", "list-sent-notification.json"))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state_of("ig0"), "submitted")

    def test_sent_automatic_is_published(self):
        self.submit("buffer")
        self.clock.advance(1500)
        self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("buffer", "list-sent-automatic.json"))
        self.assertEqual(self.state_of("ig0"), "published_seen")

    def test_sent_without_scheduling_type_is_strict(self):
        self.submit("buffer")
        self.clock.advance(1500)
        code, _, err = self.run_cli("--apply", "record", "ig0", "--evidence",
                                    self.fixture("buffer", "list-sent-no-mode.json"))
        self.assertEqual(code, 2)
        self.assertIn("schedulingType", err)

    def test_error_status_is_failed_and_needs_approval_settles_nothing(self):
        self.submit("buffer")
        self.clock.advance(1500)
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence",
                                    self.fixture("buffer", "list-needs-approval.json"))
        self.assertEqual(code, 1)
        self.assertEqual(self.state_of("ig0"), "submitted_ok")
        self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("buffer", "list-error.json"))
        self.assertEqual(self.state_of("ig0"), "failed")

    def test_restriction_on_the_login_refuses_a_buffer_operation(self):
        op = self.reserve("browser")
        self.run_cli("--apply", "record", "ig0", "--result", "error", "--error-code", "368", "--op", op)
        self.clock.advance(300)
        code, out, _ = self.run_cli("--apply", "next", "--item", "ig1", "--provider", "buffer")
        self.assertEqual(code, 1)
        self.assertIn("blocked: restriction", out)

    def test_unreported_metrics_are_null_not_zero(self):
        code, out, _ = self.run_cli("--json", "evidence", self.fixture("buffer", "metrics.json"))
        self.assertEqual(code, 0, out)
        rows = {r["metric"]: r for r in json.loads(out)["metrics"]}
        self.assertEqual(rows["reach"]["value"], 1520)
        self.assertIsNone(rows["saves"]["value"])
        self.assertIn("not a count", rows["saves"]["reason"])
        code, out, _ = self.run_cli("--json", "evidence", self.fixture("buffer", "metrics-none-yet.json"))
        self.assertIsNone(json.loads(out)["metrics"][0]["value"])

    def test_evidence_command_writes_nothing(self):
        code, out, _ = self.run_cli("--apply", "evidence", self.fixture("buffer", "list-sent-notification.json"))
        self.assertEqual(code, 0, out)
        self.assertIn("sent:notification -> submitted", out)
        self.assertFalse(self.log.exists())


class MetricoolTests(ProviderCliBase):
    def browser_upload(self):
        op = self.reserve("browser")
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--result", "uploaded", "--caption-readback",
                                    "Caption 0", "--op", op)
        self.assertEqual(code, 0, out)
        self.clock.advance(1500)

    def test_list_statuses_map_to_the_lifecycle(self):
        for name, expected in (("list-pending.json", "scheduled_seen"), ("list-published.json", "published_seen"),
                               ("list-published-no-url.json", "submitted"), ("list-awaiting.json", "submitted"),
                               ("list-error.json", "failed")):
            with self.subTest(name=name):
                self.log.unlink(missing_ok=True)
                shutil.rmtree(self.home / "ledgers", ignore_errors=True)
                self.clock = FakeClock()
                self.browser_upload()
                self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("metricool", name))
                self.assertEqual(self.state_of("ig0"), expected)

    def test_post_without_media_settles_nothing(self):
        self.browser_upload()
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", self.fixture("metricool", "list-no-media.json"))
        self.assertEqual(code, 1)
        self.assertIn("without media", out)
        self.assertEqual(self.state_of("ig0"), "submitted_ok")

    def test_metrics_evidence(self):
        code, out, _ = self.run_cli("--json", "evidence", self.fixture("metricool", "metrics.json"))
        self.assertEqual(code, 0, out)
        rows = {r["metric"]: r["value"] for r in json.loads(out)["metrics"]}
        self.assertEqual(rows["views"], 1300)
        self.assertEqual(rows["shares"], 0)


class ManualTests(ProviderCliBase):
    def test_hand_upload_with_time_counts_at_that_time(self):
        self.clock.advance(3 * 3600)
        code, out, _ = self.run_cli("--apply", "record-external", "ig0", "--caption-readback", "Caption 0",
                                    "--uploaded-at", "2026-12-14T12:30:00+01:00", "--reason", "I posted it at 12:30")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state_of("ig0"), "submitted_ok")
        entry = read_log(self.log)[-1]
        self.assertEqual((entry["provider"], entry["counts"], entry["session"]), ("manual", True, None))
        status = json.loads(self.run_cli("status", "--json")[1])
        self.assertEqual(status["meta_uploads_24h"], 1)
        self.assertEqual(status["session_meta_uploads"], 0)
        code, out, _ = self.run_cli("--apply", "session", "start")
        self.assertIn("next session allowed at 2026-12-14T13:30:00+01:00", out)
        self.clock.advance(3600)
        self.run_cli("--apply", "session", "start")
        code, out, _ = self.run_cli("--apply", "next", "--item", "ig1")
        self.assertEqual(code, 0, out)

    def test_hand_upload_without_time_is_not_guessed(self):
        code, out, _ = self.run_cli("--apply", "record-external", "ig0", "--caption-readback", "Caption 0",
                                    "--reason", "the owner uploaded it last week")
        self.assertEqual(code, 0, out)
        self.assertIn("not in the pacing counts", out)
        self.assertEqual(self.state_of("ig0"), "submitted_ok")
        status = json.loads(self.run_cli("status", "--json")[1])
        self.assertEqual(status["meta_uploads_24h"], 0)
        self.assertNotIn("uploaded_at", read_log(self.log)[-1])

    def test_hand_upload_refusals(self):
        code, out, _ = self.run_cli("--apply", "record-external", "ig0", "--caption-readback", "Caption 0",
                                    "--reason", " ")
        self.assertEqual(code, 1)
        self.assertIn("reason is required", out)
        code, out, _ = self.run_cli("--apply", "record-external", "ig0", "--caption-readback", "Caption 0",
                                    "--reason", "done", "--uploaded-at", "2026-12-20T10:00")
        self.assertEqual(code, 1)
        self.assertIn("in the future", out)
        self.run_cli("--apply", "record-external", "ig0", "--caption-readback", "Caption 0", "--reason", "done")
        code, out, _ = self.run_cli("--apply", "record-external", "ig0", "--caption-readback", "Caption 0",
                                    "--reason", "again")
        self.assertEqual(code, 1)
        self.assertIn("ig0 is submitted_ok", out)

    def test_hand_upload_with_wrong_caption_blocks(self):
        code, out, _ = self.run_cli("--apply", "record-external", "ig0", "--caption-readback", "Another caption",
                                    "--reason", "done")
        self.assertEqual(code, 1)
        self.assertEqual(self.state_of("ig0"), "caption_mismatch")
        self.assertIn("caption-mismatch", self.blocks())

    def test_manual_provider_evidence_is_refused(self):
        op = self.reserve("manual")
        path = self.fixture("postiz", "create-ok.json", provider="manual")
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--evidence", path, "--op", op)
        self.assertEqual(code, 1)
        self.assertIn("caption readback", out)


class RecordArgumentTests(ProviderCliBase):
    def test_record_without_result_or_evidence_is_an_argument_error(self):
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            main(["--manifest", str(self.manifest), "record", "ig0"], clock=self.clock, probe=probe)
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("the following arguments are required: --result", err.getvalue())

    def test_evidence_cannot_be_mixed_with_a_result(self):
        op = self.reserve("postiz")
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--result", "uploaded", "--evidence",
                                    self.fixture("postiz", "create-ok.json"), "--op", op)
        self.assertEqual(code, 1)
        self.assertIn("--evidence replaces --result", out)

    def test_providers_command_lists_them(self):
        code, out, _ = self.run_cli("providers")
        self.assertEqual(code, 0)
        self.assertIn("postiz: Postiz (optional, provider-status)", out)
        self.assertIn("metricool: Metricool (read-only", out)


if __name__ == "__main__":
    unittest.main()
