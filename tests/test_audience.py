import json
import tempfile
import unittest
from pathlib import Path

from social_planner import audience
from social_planner.log import append
from social_planner.requirements import RegistryError
from tests.helpers import item, op_of
from tests.test_metrics import MetricsBase

ROOT = Path(__file__).resolve().parents[1]
INVITE = "facebook.invite_reactors"


def task(**over):
    base = {"id": "x.test", "platform": "x", "task": "t", "where": "w", "send": "s", "sender": "agent",
            "every": 1, "max_per_day": 5, "source": "https://example.org", "verified": "2026-12-24"}
    base.update(over)
    return base


class RegistryTests(unittest.TestCase):
    def load(self, *entries, name="x"):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, f"{name}.json").write_text(json.dumps({"entries": list(entries)}), encoding="utf-8")
            return audience.load(Path(tmp))

    def test_every_scheduled_platform_has_a_daily_task(self):
        for platform in ("facebook", "instagram", "youtube", "x"):
            self.assertTrue([t for t in audience.registry().values() if t.platform == platform and t.every == 1])

    def test_x_replies_are_posted_by_the_owner(self):
        self.assertEqual({t.sender for t in audience.registry().values() if t.platform == "x"}, {"owner"})

    def test_bad_entries_are_refused(self):
        for bad, text in ((task(sender="bot"), "sender"), (task(source="a blog"), "source"),
                          (task(every=-1), "every"), (task(every=True), "every"), (task(max_per_day=0), "max_per_day"),
                          (task(verified="soon"), "verified"), (task(colour="red"), "unknown fields"),
                          (task(where=""), "missing where"), (task(platform="youtube"), "another platform")):
            with self.subTest(text), self.assertRaises(RegistryError) as caught:
                self.load(bad)
            self.assertIn(text, str(caught.exception))
        with self.assertRaises(RegistryError):
            self.load(task(), task())
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(RegistryError):
            audience.load(Path(tmp))

    def test_no_task_follows_anyone(self):
        self.assertEqual({t.id.split(".")[1] for t in audience.registry().values()},
                         {"invite_reactors", "reply_comments", "reply_replies"})

    def test_the_readme_lists_every_task(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for name in audience.registry():
            self.assertIn(f"`{name}`", readme)


class AudienceTests(MetricsBase):
    def default_items(self):
        when = "2026-12-28T19:00"
        return [item("f1", platform="facebook", scheduled=when), item("i1", scheduled=when),
                item("x1", platform="x", scheduled=when)]

    def rows(self, *args):
        return {(r["task"], r["account"]): r for r in self.json_of("audience", *args)["tasks"]}

    def row(self, name=INVITE, account="main"):
        return self.rows()[name, account]

    def ok(self, *args):
        code, out, err = self.run_cli(*args)
        self.assertEqual(code, 0, out + err)
        return out

    def refused(self, text, *args):
        code, out, _ = self.run_cli(*args)
        self.assertEqual(code, 1, out)
        self.assertIn(text, out)

    def done(self, *args, name=INVITE):
        return self.ok("audience", "done", name, *args, "--apply")

    def test_daily_tasks_start_due_for_the_platforms_in_the_manifest(self):
        rows = self.rows()
        self.assertEqual({r["platform"] for r in rows.values()}, {"facebook", "instagram", "x"})
        self.assertEqual(rows[INVITE, "main"]["state"], "due")
        self.assertEqual({r["platform"] for r in self.rows("status", "--platform", "youtube").values()}, {"youtube"})

    def test_a_check_settles_the_day_and_the_next_day_is_due_again(self):
        self.done("--waiting", "3")
        self.assertEqual((self.row()["state"], self.row()["next"]), ("done", "2026-12-21"))
        self.clock.advance(12 * 3600)
        self.assertEqual(self.row()["state"], "due")

    def test_the_day_is_the_manifest_day(self):
        self.clock.current = self.clock.current.replace(hour=23, minute=30)
        self.done("--waiting", "0")
        self.clock.advance(3600)
        self.assertEqual(self.row()["state"], "due")

    def test_how_often_and_how_many_are_set_from_the_command_line(self):
        self.done("--waiting", "3")
        for every, expected in (("weekly", "2026-12-27"), ("3", "2026-12-23"), ("daily", "2026-12-21")):
            self.ok("audience", "set", INVITE, "--every", every, "--apply")
            self.assertEqual(self.row()["next"], expected)
        self.ok("audience", "set", INVITE, "--every", "off", "--apply")
        self.assertEqual((self.row()["state"], self.row()["next"]), ("off", None))
        self.ok("audience", "set", INVITE, "--max", "7", "--apply")
        self.assertEqual((self.row()["every"], self.row()["max_per_day"]), (0, 7))

    def test_a_platform_or_every_task_is_set_at_once(self):
        self.ok("audience", "set", "facebook", "--every", "2", "--apply")
        rows = self.rows()
        self.assertEqual({r["every"] for r in rows.values() if r["platform"] == "facebook"}, {2})
        self.assertEqual({r["every"] for r in rows.values() if r["platform"] == "x"}, {1})
        self.ok("audience", "set", "all", "--every", "off", "--apply")
        self.assertEqual({r["state"] for r in self.rows().values()}, {"off"})

    def test_a_setting_for_a_removed_task_is_ignored(self):
        append(self.dir / audience.FILE_NAME, {"cmd": "audience-set", "tasks": ["facebook.follow_back", INVITE],
                                               "every": 3}, self.clock.now())
        append(self.dir / audience.FILE_NAME, {"cmd": "audience-done", "task": "facebook.follow_back",
                                               "account": "main", "waiting": 1, "sent": 0}, self.clock.now())
        self.assertEqual(self.row()["every"], 3)
        self.assertNotIn("follow_back", self.ok("audience", "report"))

    def test_bad_settings_are_refused(self):
        self.refused("--every or --max", "audience", "set", INVITE)
        self.refused("daily, weekly, off", "audience", "set", INVITE, "--every", "hourly")
        self.refused("daily, weekly, off", "audience", "set", INVITE, "--every", "0")
        self.refused("at least 1", "audience", "set", INVITE, "--max", "0")
        self.refused("unknown task", "audience", "set", "facebook.poke", "--every", "daily")

    def test_nothing_is_written_without_apply(self):
        self.assertIn("DRY RUN", self.ok("audience", "set", INVITE, "--every", "off"))
        self.assertIn("DRY RUN", self.ok("audience", "done", INVITE, "--waiting", "1"))
        self.assertFalse((self.dir / audience.FILE_NAME).exists())
        self.assertEqual(self.row()["state"], "due")

    def test_sending_needs_the_owner_and_counts_toward_the_day(self):
        self.refused("--approved-by", "audience", "done", INVITE, "--waiting", "9", "--sent", "4")
        self.refused("--approved-by", "audience", "done", INVITE, "--waiting", "9", "--sent", "4", "--approved-by", " ")
        self.done("--waiting", "9", "--sent", "4", "--approved-by", "Sam")
        self.done("--waiting", "5", "--sent", "2", "--approved-by", "Sam")
        row = self.row()
        self.assertEqual((row["sent_today"], row["left_today"]), (6, row["max_per_day"] - 6))
        self.clock.advance(86400)
        self.assertEqual(self.row()["sent_today"], 0)

    def test_going_over_the_daily_limit_is_recorded_and_said(self):
        self.ok("audience", "set", INVITE, "--max", "3", "--apply")
        self.assertIn("WARNING", self.done("--waiting", "9", "--sent", "5", "--approved-by", "Sam"))
        self.assertEqual((self.row()["sent_today"], self.row()["left_today"]), (5, 0))

    def test_counts_must_make_sense(self):
        self.refused("more than were waiting", "audience", "done", INVITE, "--waiting", "1", "--sent", "2",
                     "--approved-by", "Sam")
        self.refused("negative", "audience", "done", INVITE, "--waiting", "-1")
        self.refused("negative", "audience", "done", INVITE, "--waiting", "1", "--followers", "-1")

    def test_a_platform_warning_holds_both_meta_platforms_until_the_owner_resumes(self):
        out = self.done("--waiting", "9", "--stopped", "You're sending too many")
        self.assertIn("Tell the owner", out)
        self.clock.advance(3 * 86400)
        rows = self.rows()
        self.assertEqual({r["state"] for r in rows.values()
                          if r["platform"] in ("facebook", "instagram") and r["every"]}, {"held"})
        self.assertIn("sending too many", rows[INVITE, "main"]["hold"])
        self.assertEqual(rows["x.reply_replies", "main"]["state"], "due")
        self.refused("owner's words", "audience", "resume", "facebook", "--reason", " ")
        self.refused("name one platform", "audience", "resume", "all", "--reason", "go on")
        self.refused("nothing is held", "audience", "resume", "x", "--reason", "go on")
        self.ok("audience", "resume", "facebook", "--reason", "go on", "--apply")
        self.assertEqual(self.row()["state"], "due")
        self.assertEqual(self.row("instagram.reply_comments")["state"], "due")

    def test_a_restricted_login_holds_meta_tasks(self):
        self.ok("session", "start", "--apply", "--new-log")
        op = op_of(self.ok("next", "--item", "f1", "--apply"))
        self.run_cli("record", "f1", "--result", "error", "--error-code", "1390008", "--message", "blocked",
                     "--op", op, "--apply")
        self.assertEqual(self.row()["state"], "held")
        self.assertIn("restriction", self.row()["hold"])
        self.assertEqual(self.row("x.reply_replies")["state"], "due")

    def test_a_pause_holds_everything(self):
        self.ok("pause", "--reason", "holiday", "--apply")
        self.assertEqual({r["state"] for r in self.rows().values() if r["every"]}, {"held"})

    def test_accounts_are_tracked_apart(self):
        self.manifest.write_text(json.dumps({"version": 1, "timezone": "Europe/Paris", "items": [
            item("a", platform="x"), item("b", platform="x", account="second")]}), encoding="utf-8")
        self.refused("--account", "audience", "done", "x.reply_replies", "--waiting", "1")
        self.refused("no account", "audience", "done", "x.reply_replies", "--waiting", "1", "--account", "third")
        self.done("--waiting", "1", "--account", "second", name="x.reply_replies")
        self.assertEqual(self.row("x.reply_replies", "second")["state"], "done")
        self.assertEqual(self.row("x.reply_replies", "main")["state"], "due")

    def test_text_says_where_who_sends_and_what_is_left(self):
        out = self.ok("audience")
        for text in ("DUE", INVITE, "Creator Dashboard", "every day", "the owner sends", "Nothing is sent without"):
            self.assertIn(text, out)

    def test_report_adds_up_the_checks_and_the_followers(self):
        self.done("--waiting", "9", "--sent", "4", "--approved-by", "Sam", "--followers", "100")
        self.clock.advance(86400)
        self.done("--waiting", "5", "--sent", "5", "--approved-by", "Sam", "--followers", "103")
        result = self.json_of("audience", "report", "--days", "7")
        row = next(r for r in result["tasks"] if r["task"] == INVITE)
        self.assertEqual((row["checks"], row["sent"], row["waiting_last"]), (2, 9, 5))
        self.assertEqual(result["followers"], [{"platform": "facebook", "account": "main", "first": 100, "last": 103,
                                                "change": 3, "readings": 2}])
        self.assertIn("not what caused it", self.ok("audience", "report"))
        self.clock.advance(40 * 86400)
        self.assertEqual(self.json_of("audience", "report", "--days", "7")["tasks"], [])
        self.refused("at least 1", "audience", "report", "--days", "0")

    def test_the_file_holds_counts_only(self):
        self.done("--waiting", "9", "--sent", "4", "--approved-by", "Sam")
        entry = json.loads((self.dir / audience.FILE_NAME).read_text(encoding="utf-8"))
        self.assertEqual(set(entry), {"ts", "version", "schema", "cmd", "task", "account", "waiting", "sent",
                                      "approved_by"})


if __name__ == "__main__":
    unittest.main()
