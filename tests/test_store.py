import io
import json
import multiprocessing
import os
import tempfile
import time
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from social_planner import store
from social_planner.cli import main
from social_planner.log import SCHEMA, read_log
from social_planner.media import Probe
from tests.helpers import FakeClock, isolate_home, item, op_of, write_manifest

LEGACY = [
    {"ts": "2026-12-14T08:00:00+01:00", "version": "0.3.0", "cmd": "session-start", "id": "s1"},
    {"ts": "2026-12-14T08:01:00+01:00", "version": "0.3.0", "cmd": "next", "item": "a", "platform": "instagram"},
    {"ts": "2026-12-14T08:03:00+01:00", "version": "0.3.0", "cmd": "record", "item": "a", "platform": "instagram",
     "result": "uploaded", "matched": True, "platform_id": "P1"},
    {"ts": "2026-12-14T08:06:00+01:00", "version": "0.3.0", "cmd": "next", "item": "b", "platform": "instagram"},
    {"ts": "2026-12-14T08:08:00+01:00", "version": "0.3.0", "cmd": "record", "item": "b", "platform": "instagram",
     "result": "error", "code": "1390008", "block": {"kind": "restriction", "item": "b", "code": "1390008"}},
    {"ts": "2026-12-14T08:30:00+01:00", "version": "0.3.0", "cmd": "unblock", "reason": "owner said go on"},
    {"ts": "2026-12-14T08:40:00+01:00", "version": "0.3.0", "cmd": "next", "item": "c", "platform": "instagram"},
]


def probe(path):
    return Probe(duration_s=20.0, size_bytes=100, video_codec="h264", width=1080, height=1920)


def _race(home, manifest, barrier, results, use_lock):
    os.environ["SOCIAL_PLANNER_HOME"] = home
    import social_planner.cli as cli
    real = cli.read_log

    def slow(path):
        entries = real(path)
        time.sleep(0.5)
        return entries

    cli.read_log = slow
    if not use_lock:
        cli.store.Lock = lambda *a, **k: nullcontext()
    barrier.wait()
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        results.put(cli.main(["--manifest", manifest, "next", "--apply"], clock=FakeClock()))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.home = isolate_home(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.clock = FakeClock()

    def make(self, name, items, **kw):
        folder = self.dir / name
        folder.mkdir()
        return write_manifest(folder, items, **kw)

    def run_cli(self, manifest, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(manifest), *args], clock=self.clock, probe=probe)
        return code, out.getvalue(), err.getvalue()

    def upload(self, manifest, item_id, caption):
        code, out, _ = self.run_cli(manifest, "next", "--apply", "--new-log", "--item", item_id)
        self.assertEqual(code, 0, out)
        code, out, _ = self.run_cli(manifest, "record", item_id, "--result", "uploaded", "--caption-readback", caption,
                                    "--op", op_of(out), "--apply")
        self.assertEqual(code, 0, out)

    def test_tests_never_use_the_real_home(self):
        real = Path.home() / ".local" / "state" / "social-planner"
        self.assertNotEqual(store.home(), real)
        self.assertEqual(store.home(), self.home)

    def race(self, use_lock):
        manifest = self.make("m", [item(f"ig{n}", scheduled=f"2026-12-1{5 + n}T19:00") for n in range(3)])
        self.assertEqual(self.run_cli(manifest, "session", "start", "--apply", "--new-log")[0], 0)
        ctx = multiprocessing.get_context("spawn")
        barrier, results = ctx.Barrier(2), ctx.Queue()
        procs = [ctx.Process(target=_race, args=(str(self.home), str(manifest), barrier, results, use_lock))
                 for _ in range(2)]
        for p in procs:
            p.start()
        for p in procs:
            p.join(60)
        codes = sorted(results.get(timeout=5) for _ in procs)
        issued = [e["item"] for e in read_log(manifest.parent / "planner-log.jsonl") if e["cmd"] == "next"]
        return codes, issued

    def test_race_without_the_lock_issues_the_same_item_twice(self):
        self.assertEqual(self.race(use_lock=False), ([0, 0], ["ig0", "ig0"]))

    def test_race_with_the_lock_issues_one_item(self):
        self.assertEqual(self.race(use_lock=True), ([0, 1], ["ig0"]))

    def test_one_login_shares_session_cap_gap_and_24h_count(self):
        a = self.make("a", [item(f"a{n}", caption=f"A{n}", scheduled=f"2026-12-1{5 + n}T19:00") for n in range(3)],
                      meta_uploads_per_session=2)
        b = self.make("b", [item(f"b{n}", caption=f"B{n}", scheduled=f"2026-12-1{5 + n}T19:00") for n in range(3)],
                      meta_uploads_per_session=2)
        self.run_cli(a, "session", "start", "--apply", "--new-log")
        self.upload(a, "a0", "A0")
        code, out, _ = self.run_cli(b, "next", "--apply", "--new-log")
        self.assertEqual(code, 1)
        self.assertIn("wait", out)
        self.clock.advance(120)
        self.upload(b, "b0", "B0")
        self.clock.advance(120)
        code, out, _ = self.run_cli(a, "next", "--apply")
        self.assertIn("session cap of 2", out)
        self.assertIn("Meta uploads in the last 24 h: 2", self.run_cli(b, "status")[1])

    def test_an_error_in_one_manifest_resets_the_ramp_for_the_whole_login(self):
        a = self.make("a", [item(f"a{n}", caption=f"A{n}", scheduled="2026-12-30T19:00") for n in range(7)])
        b = self.make("b", [item(f"b{n}", platform="facebook", caption=f"B{n}", scheduled="2026-12-30T19:00")
                            for n in range(2)])
        for n in range(7):
            self.run_cli(a, "session", "start", "--apply", "--new-log")
            self.upload(a, f"a{n}", f"A{n}")
            self.run_cli(a, "session", "end", "--apply")
            self.clock.advance(86400)
        self.assertEqual(json.loads(self.run_cli(a, "status", "--json")[1])["meta_cap_24h"], 12)
        self.run_cli(b, "session", "start", "--apply", "--new-log")
        code, out, _ = self.run_cli(b, "next", "--apply", "--new-log")
        self.run_cli(b, "record", "b0", "--result", "error", "--outcome", "none", "--op", op_of(out), "--apply",
                     "--message", "You've used all 8 of your Facebook links this month.")
        self.assertEqual(json.loads(self.run_cli(a, "status", "--json")[1])["meta_cap_24h"], 12)
        self.clock.advance(120)
        code, out, _ = self.run_cli(b, "next", "--apply", "--new-log")
        self.run_cli(b, "record", "b1", "--result", "error", "--op", op_of(out), "--apply",
                     "--message", "Something went wrong")
        self.assertEqual(json.loads(self.run_cli(a, "status", "--json")[1])["meta_cap_24h"], 10)

    def test_link_posts_count_across_manifests_on_one_login(self):
        a = self.make("a", [item("a0", platform="facebook", caption="A0 https://example.org/a",
                                 link="https://example.org/a", scheduled="2026-12-20T19:00")])
        b = self.make("b", [item("b0", platform="facebook", caption="B0 https://example.org/b",
                                 link="https://example.org/b", scheduled="2026-12-21T19:00")],
                      link_quota={"facebook": 1})
        self.run_cli(a, "session", "start", "--apply", "--new-log")
        self.upload(a, "a0", "A0 https://example.org/a")
        self.clock.advance(120)
        code, out, _ = self.run_cli(b, "next", "--apply", "--new-log")
        self.assertEqual(code, 1)
        self.assertIn("facebook link quota of 1", out)

    def test_pause_stops_next_in_every_manifest_until_resume(self):
        a = self.make("a", [item("a0", caption="A0", scheduled="2026-12-20T19:00")])
        b = self.make("b", [item("b0", platform="youtube", caption="B0", title="T", scheduled="2026-12-21T19:00")])
        self.run_cli(a, "session", "start", "--apply", "--new-log")
        self.assertEqual(self.run_cli(a, "pause", "--reason", "owner: stop everything", "--apply")[0], 0)
        for manifest in (a, b):
            code, out, _ = self.run_cli(manifest, "next", "--apply", "--new-log")
            self.assertEqual(code, 1)
            self.assertIn("paused at", out)
        self.assertEqual(self.run_cli(b, "resume", "--reason", " ", "--apply")[0], 1)
        self.assertEqual(self.run_cli(b, "resume", "--reason", "owner: go on", "--apply")[0], 0)
        self.assertEqual(self.run_cli(a, "next", "--apply")[0], 0)

    def test_a_torn_pause_line_counts_as_paused(self):
        a = self.make("a", [item("a0", caption="A0", scheduled="2026-12-20T19:00")])
        self.run_cli(a, "session", "start", "--apply", "--new-log")
        store.ensure_home(self.home)
        store.control_path(self.home).write_text('{"cmd": "pause", "reas', encoding="utf-8")
        code, out, _ = self.run_cli(a, "next", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("cannot be read, so the planner treats it as a pause", out)
        self.assertEqual(self.run_cli(a, "resume", "--reason", "owner: checked the file", "--apply")[0], 0)
        self.assertEqual(self.run_cli(a, "next", "--apply")[0], 0)

    def test_pause_works_while_another_command_holds_the_lock(self):
        a = self.make("a", [item("a0", caption="A0", scheduled="2026-12-20T19:00")])
        store.ensure_home(self.home)
        store.lock_path(self.home).write_text("held by a test", encoding="utf-8")
        self.assertEqual(self.run_cli(a, "pause", "--reason", "owner: stop", "--apply")[0], 0)
        self.assertIsNotNone(store.paused(self.home))

    def test_a_reservation_holds_the_login_for_every_manifest(self):
        a = self.make("a", [item("a0", caption="A0")])
        b = self.make("b", [item("b0", caption="B0")])
        self.run_cli(a, "session", "start", "--apply", "--new-log")
        self.run_cli(a, "next", "--apply")
        self.clock.advance(300)
        code, out, _ = self.run_cli(b, "next", "--apply", "--new-log")
        self.assertEqual(code, 1)
        self.assertIn("reserved for a0", out)
        self.assertEqual(self.run_cli(b, "next", "--platform", "youtube")[0], 1)

    def test_a_restriction_on_one_manifest_blocks_the_other(self):
        a = self.make("a", [item("a0", caption="A0")])
        b = self.make("b", [item("b0", caption="B0")])
        self.run_cli(a, "session", "start", "--apply", "--new-log")
        op = op_of(self.run_cli(a, "next", "--apply")[1])
        self.run_cli(a, "record", "a0", "--result", "error", "--error-code", "1390008", "--op", op, "--apply")
        self.clock.advance(3600)
        code, out, _ = self.run_cli(b, "next", "--apply", "--new-log")
        self.assertIn("restriction", out)
        self.run_cli(b, "unblock", "--kind", "restriction", "--reason", "owner: go on", "--apply", "--new-log")
        self.assertNotIn("restriction", self.run_cli(a, "status")[1])

    def test_different_logins_have_separate_budgets(self):
        a = self.make("a", [item("a0", caption="A0")], meta_uploads_per_24h=1)
        b_items = [item("b0", caption="B0", account="studio")]
        b = self.make("b", b_items, meta_uploads_per_24h=1)
        data = json.loads(b.read_text(encoding="utf-8"))
        data["accounts"] = {"studio": {"login": "meta-studio"}}
        b.write_text(json.dumps(data), encoding="utf-8")
        self.run_cli(a, "session", "start", "--apply", "--new-log")
        self.upload(a, "a0", "A0")
        self.assertEqual(self.run_cli(b, "session", "start", "--apply", "--new-log")[0], 0)
        self.upload(b, "b0", "B0")
        self.assertTrue((self.home / "ledgers" / "meta-studio.jsonl").exists())

    def test_logins_are_validated(self):
        m = self.make("m", [item("x", account="one"), item("y", account="two")])
        data = json.loads(m.read_text(encoding="utf-8"))
        data["accounts"] = {"one": {"login": "meta-one"}, "two": {"login": "../escape"}}
        m.write_text(json.dumps(data), encoding="utf-8")
        code, _, err = self.run_cli(m, "status")
        self.assertEqual(code, 2)
        self.assertIn("accounts.two.login must be", err)
        data["accounts"]["two"]["login"] = "meta-two"
        m.write_text(json.dumps(data), encoding="utf-8")
        self.assertIn("must use one login", self.run_cli(m, "status")[2])

    def legacy(self):
        m = self.make("m", [item(n, caption=n.upper(), scheduled="2026-12-20T19:00") for n in "abcd"])
        log = m.parent / "planner-log.jsonl"
        log.write_text("".join(json.dumps(e) + "\n" for e in LEGACY), encoding="utf-8")
        return m, log

    def test_a_log_from_an_older_version_must_be_migrated_before_writing(self):
        m, _ = self.legacy()
        self.clock.current = self.clock.current.replace(hour=9)
        code, out, err = self.run_cli(m, "status")
        self.assertIn("doctor --migrate --apply", err)
        code, _, err = self.run_cli(m, "record", "c", "--result", "uploaded", "--caption-readback", "C", "--apply")
        self.assertEqual(code, 2)
        self.assertIn("predate the login ledger", err)

    def test_migration_keeps_counts_blocks_and_the_pending_item(self):
        m, log = self.legacy()
        self.clock.current = self.clock.current.replace(hour=9)
        before = json.loads(self.run_cli(m, "status", "--json")[1])
        self.assertEqual(self.run_cli(m, "doctor", "--migrate")[0], 0)
        self.assertEqual(self.run_cli(m, "doctor", "--migrate", "--apply")[0], 0)
        after = json.loads(self.run_cli(m, "status", "--json")[1])
        for key in ("meta_uploads_24h", "pending", "blocks"):
            self.assertEqual(before[key], after[key], key)
        self.assertIn("Nothing to migrate", self.run_cli(m, "doctor", "--migrate", "--apply")[1])
        self.assertEqual(self.run_cli(m, "doctor")[0], 1)
        code, out, _ = self.run_cli(m, "record", "c", "--result", "uploaded", "--caption-readback", "C", "--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual(len([e for e in read_log(log) if "schema" not in e]), len(LEGACY))

    def test_migration_markers_use_the_full_path(self):
        first, _ = self.legacy()
        second = self.make("second", [item(n, caption=n.upper(), scheduled="2026-12-20T19:00") for n in "abcd"])
        (second.parent / "planner-log.jsonl").write_text("".join(json.dumps(e) + "\n" for e in LEGACY),
                                                       encoding="utf-8")
        self.clock.current = self.clock.current.replace(hour=9)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(first.parent)
        self.assertEqual(self.run_cli("manifest.json", "doctor", "--migrate", "--apply")[0], 0)
        os.chdir(second.parent)
        self.assertIn("predate the login ledger", self.run_cli("manifest.json", "status")[2])

    def test_migration_does_not_lift_a_newer_restriction(self):
        m, _ = self.legacy()
        other = self.make("other", [item("z", caption="Z")])
        self.clock.current = self.clock.current.replace(hour=10)
        self.run_cli(other, "session", "start", "--apply", "--new-log")
        op = op_of(self.run_cli(other, "next", "--apply")[1])
        self.run_cli(other, "record", "z", "--result", "error", "--error-code", "368", "--op", op, "--apply")
        self.run_cli(m, "doctor", "--migrate", "--apply")
        self.assertIn("restriction", self.run_cli(m, "status")[1])

    def test_an_old_unblock_of_a_caption_mismatch_does_not_lift_a_restriction(self):
        other = self.make("other", [item("z", caption="Z")])
        self.clock.current = self.clock.current.replace(hour=7)
        self.run_cli(other, "session", "start", "--apply", "--new-log")
        op = op_of(self.run_cli(other, "next", "--apply")[1])
        self.run_cli(other, "record", "z", "--result", "error", "--error-code", "368", "--op", op, "--apply")
        m = self.make("m", [item("a", caption="A", scheduled="2026-12-20T19:00")])
        (m.parent / "planner-log.jsonl").write_text("".join(json.dumps(e) + "\n" for e in [
            {"ts": "2026-12-14T08:00:00+01:00", "cmd": "session-start", "id": "s1"},
            {"ts": "2026-12-14T08:01:00+01:00", "cmd": "next", "item": "a", "platform": "instagram"},
            {"ts": "2026-12-14T08:03:00+01:00", "cmd": "record", "item": "a", "platform": "instagram",
             "result": "uploaded", "matched": False, "block": {"kind": "caption-mismatch", "item": "a"}},
            {"ts": "2026-12-14T08:30:00+01:00", "cmd": "unblock", "reason": "owner accepts the caption"},
        ]), encoding="utf-8")
        self.clock.current = self.clock.current.replace(hour=9)
        self.run_cli(m, "doctor", "--migrate", "--apply")
        self.assertIn("restriction on z", self.run_cli(m, "status")[1])

    def test_an_old_error_keeps_its_old_meaning_after_the_upgrade(self):
        m = self.make("m", [item("a", caption="A", scheduled="2026-12-20T19:00")])
        (m.parent / "planner-log.jsonl").write_text("".join(json.dumps(e) + "\n" for e in [
            {"ts": "2026-12-14T08:00:00+01:00", "cmd": "session-start", "id": "s1"},
            {"ts": "2026-12-14T08:01:00+01:00", "cmd": "next", "item": "a", "platform": "instagram"},
            {"ts": "2026-12-14T08:03:00+01:00", "cmd": "record", "item": "a", "platform": "instagram",
             "result": "error", "code": "500"},
        ]), encoding="utf-8")
        self.clock.current = self.clock.current.replace(hour=10)
        self.run_cli(m, "doctor", "--migrate", "--apply")
        status = json.loads(self.run_cli(m, "status", "--json")[1])
        self.assertEqual((status["blocks"], status["meta_uploads_24h"]), ([], 1))

    def test_a_newer_schema_refuses_writes(self):
        m = self.make("m", [item("a")])
        self.run_cli(m, "session", "start", "--apply", "--new-log")
        log = m.parent / "planner-log.jsonl"
        with log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": "2026-12-14T10:00:01+01:00", "cmd": "audit", "schema": SCHEMA + 1}) + "\n")
        code, _, err = self.run_cli(m, "next", "--apply")
        self.assertEqual(code, 2)
        self.assertIn("newer planner", err)
        self.assertEqual(self.run_cli(m, "status")[0], 0)

    def test_an_unknown_safety_entry_stops_meta_uploads(self):
        m = self.make("m", [item("a")])
        self.run_cli(m, "session", "start", "--apply", "--new-log")
        with (m.parent / "planner-log.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": "2026-12-14T10:00:01+01:00", "cmd": "quota", "safety": True,
                                 "schema": 2}) + "\n")
        self.assertIn("does not know", self.run_cli(m, "next", "--apply")[1])

    def test_a_held_lock_refuses_and_names_the_holder(self):
        m = self.make("m", [item("a")])
        store.ensure_home(self.home)
        (self.home / "lock").write_text(json.dumps({"pid": 4242, "host": "elsewhere", "command": "next",
                                                    "started": "2026-12-14T09:00:00+01:00"}), encoding="utf-8")
        with mock.patch.object(store, "LOCK_WAIT_SECONDS", 0.1):
            code, _, err = self.run_cli(m, "session", "start", "--apply", "--new-log")
        self.assertEqual(code, 2)
        self.assertIn("pid 4242 on elsewhere", err)
        self.assertEqual(self.run_cli(m, "status")[0], 0)
        self.assertIn("Lock: held", self.run_cli(m, "doctor")[1])
        self.assertIn("--reason", self.run_cli(m, "doctor", "--break-lock", "--apply")[1])
        self.assertEqual(self.run_cli(m, "doctor", "--break-lock", "--reason", "owner: it crashed", "--apply")[0], 0)
        self.assertFalse((self.home / "lock").exists())
        self.assertEqual(self.run_cli(m, "session", "start", "--apply", "--new-log")[0], 0)

    def test_a_killed_process_leaves_a_lock_and_a_torn_ledger_that_can_be_fixed(self):
        m = self.make("m", [item("a")])
        self.run_cli(m, "session", "start", "--apply", "--new-log")
        ledger = self.home / "ledgers" / "meta-default.jsonl"
        with ledger.open("a", encoding="utf-8") as fh:
            fh.write('{"ts": "2026-12-14T10:00:05+01:00", "cmd": "ne')
        (self.home / "lock").write_text(json.dumps({"pid": 1, "host": "here", "command": "next"}), encoding="utf-8")
        code, out, _ = self.run_cli(m, "doctor", "--break-lock", "--reason", "owner: it was killed", "--apply")
        self.assertEqual(code, 0)
        self.assertIn("not logged", out)
        self.assertEqual(self.run_cli(m, "status")[0], 0)
        code, out, _ = self.run_cli(m, "doctor", "--migrate", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("doctor --repair --apply first", out)
        self.assertEqual(self.run_cli(m, "doctor", "--repair", "--apply")[0], 0)
        self.assertEqual(self.run_cli(m, "next", "--apply")[0], 0)

    def test_append_never_buries_an_incomplete_line(self):
        m = self.make("m", [item("a")])
        self.run_cli(m, "session", "start", "--apply", "--new-log")
        log = m.parent / "planner-log.jsonl"
        with log.open("a", encoding="utf-8") as fh:
            fh.write('{"ts": "2026-12-14T10:00:05+01:00", "cmd": "ne')
        from social_planner.log import LogError, append
        with self.assertRaises(LogError):
            append(log, {"cmd": "audit"}, self.clock.now())
        self.assertTrue(log.read_text(encoding="utf-8").endswith('"cmd": "ne'))

    def test_a_reservation_that_reached_only_the_ledger_can_be_recorded(self):
        m = self.make("m", [item("a", caption="A"), item("b", caption="B", scheduled="2026-12-16T19:00")])
        self.run_cli(m, "session", "start", "--apply", "--new-log")
        import social_planner.cli as cli
        real, calls = cli.append, []

        def failing(path, entry, now):
            calls.append(path)
            if len(calls) == 2:
                raise OSError("disk full")
            return real(path, entry, now)

        with mock.patch.object(cli, "append", failing):
            self.assertEqual(self.run_cli(m, "next", "--apply")[0], 2)
        code, out, _ = self.run_cli(m, "status")
        op = op_of(out)
        code, out, _ = self.run_cli(m, "record", "a", "--result", "uploaded", "--caption-readback", "A",
                                    "--op", op, "--apply")
        self.assertEqual(code, 0, out)
        self.clock.advance(120)
        self.assertEqual(self.run_cli(m, "next", "--apply")[0], 0)

    def test_a_holder_whose_lock_was_broken_leaves_the_next_lock_alone(self):
        first = store.Lock(self.home, "next")
        first.__enter__()
        (self.home / "lock").unlink()
        with store.Lock(self.home, "record"):
            first.__exit__(None, None, None)
            self.assertTrue((self.home / "lock").exists())
        self.assertFalse((self.home / "lock").exists())

    def test_the_lock_is_released_after_a_refusal(self):
        m = self.make("m", [item("a")])
        self.assertEqual(self.run_cli(m, "next", "--apply", "--new-log")[0], 1)
        self.assertFalse((self.home / "lock").exists())

    def test_an_expired_reservation_still_holds_the_item(self):
        m = self.make("m", [item("a"), item("b", scheduled="2026-12-16T19:00")])
        self.run_cli(m, "session", "start", "--apply", "--new-log")
        self.run_cli(m, "next", "--apply")
        self.clock.advance(3600)
        self.assertIn("Reservation expired", self.run_cli(m, "status")[1])
        self.assertIn("still pending", self.run_cli(m, "next", "--apply")[1])

    def test_repair_moves_an_incomplete_line_to_quarantine(self):
        m = self.make("m", [item("a")])
        self.run_cli(m, "session", "start", "--apply", "--new-log")
        log = m.parent / "planner-log.jsonl"
        with log.open("a", encoding="utf-8") as fh:
            fh.write('{"ts": "2026-12-14T10:00:05+01:00", "cmd": "ne')
        self.assertEqual(self.run_cli(m, "next", "--apply")[0], 2)
        self.assertEqual(self.run_cli(m, "doctor", "--repair", "--apply")[0], 0)
        moved = list((self.home / "quarantine").iterdir())
        self.assertEqual(moved[0].read_text(encoding="utf-8"), '{"ts": "2026-12-14T10:00:05+01:00", "cmd": "ne')
        self.assertEqual(self.run_cli(m, "next", "--apply")[0], 0)


if __name__ == "__main__":
    unittest.main()
