import unittest
from datetime import datetime, timedelta

from social_planner.manifest import ManifestError, load_manifest
from social_planner.model import Rules
from social_planner.pacing import ramp
from social_planner.variety import check, planned_posts
from social_planner.weekly import slots
from tests import test_gate
from tests.helpers import item, write_manifest
from tests.test_pacing import DAY0, PARIS, state_with


class HourlyGateTests(unittest.TestCase):
    setUp = test_gate.GateTests.setUp
    tearDown = test_gate.GateTests.tearDown
    state = test_gate.GateTests.state
    apply, start, end = test_gate.GateTests.apply, test_gate.GateTests.start, test_gate.GateTests.end
    next, record = test_gate.GateTests.next, test_gate.GateTests.record
    upload_one, use = test_gate.GateTests.upload_one, test_gate.GateTests.use
    assertRefused = test_gate.GateTests.assertRefused

    def plan(self, **rules):
        self.use([item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"I{n}") for n in range(8)],
                 meta_uploads_per_hour=3, **rules)

    def test_the_fourth_upload_waits_for_the_first_to_be_an_hour_old(self):
        self.plan()
        self.start()
        first = self.clock.now()
        for _ in range(3):
            self.upload_one()
        self.assertRefused(self.next, "hourly limit of 3 Meta uploads reached; next upload allowed at")
        self.clock.current = first + timedelta(minutes=59, seconds=59)
        self.assertRefused(self.next, "hourly limit of 3")
        self.clock.current = first + timedelta(minutes=60)
        self.assertEqual(self.next()["item"], "ig3")

    def test_a_new_session_needs_no_break_and_does_not_reset_the_hour(self):
        self.plan()
        self.start()
        for _ in range(3):
            self.upload_one()
        self.end()
        self.start()
        self.assertRefused(self.next, "hourly limit of 3")

    def test_the_daily_stop_still_applies(self):
        self.plan(meta_uploads_per_24h=4)
        self.start()
        for _ in range(4):
            self.upload_one()
            self.clock.advance(3600)
        self.assertRefused(self.next, "24 h cap of 4 Meta uploads reached")

    def test_a_restriction_still_blocks(self):
        self.plan()
        self.start()
        self.record(self.next()["item"], result="error", code="1390008")
        self.clock.advance(2 * 3600)
        self.assertRefused(self.next, "blocked: restriction")


class HourlyPlanningTests(unittest.TestCase):
    def test_weekly_never_plans_more_than_the_hourly_limit(self):
        rules = Rules(meta_uploads_per_hour=3, meta_uploads_per_24h=20, meta_uploads_ceiling_24h=20,
                      meta_uploads_per_platform_24h=10)
        wanted = ["facebook", "instagram"] * 20
        times = [t for t, _ in slots(state_with(), rules, PARIS, DAY0, DAY0 + timedelta(hours=24), wanted)]
        self.assertEqual(len(times), 20)
        for t in times:
            self.assertLessEqual(sum(1 for u in times if t - timedelta(hours=1) < u <= t), 3)


class AfterErrorTests(unittest.TestCase):
    rules = Rules(meta_uploads_per_24h=20, meta_uploads_ceiling_24h=20, meta_uploads_after_error_24h=10)

    def cap(self, day, **state):
        return ramp(state_with(**state), self.rules, DAY0 + timedelta(days=day)).cap

    def test_no_error_keeps_the_full_daily_stop(self):
        self.assertEqual(self.cap(3, uploads=[0, 1, 2]), 20)

    def test_an_error_lowers_the_stop_until_enough_clean_days(self):
        days = [0, 1] + list(range(3, 10))
        self.assertEqual(self.cap(3, uploads=days, errors=[2]), 10)
        self.assertEqual(self.cap(10, uploads=days, errors=[2]), 20)


class ManifestRuleTests(unittest.TestCase):
    setUp = test_gate.GateTests.setUp
    tearDown = test_gate.GateTests.tearDown

    def problems(self, **rules):
        with self.assertRaises(ManifestError) as caught:
            load_manifest(write_manifest(self.dir, [item("a")], **rules))
        return "\n".join(caught.exception.problems)

    def test_bad_values_are_refused(self):
        self.assertIn("meta_uploads_per_hour", self.problems(meta_uploads_per_hour=0))
        self.assertIn("must not be above", self.problems(meta_uploads_after_error_24h=11))
        for bad in ({"tiktok": 2}, {"facebook": 0}, {"facebook": True}, 2):
            self.assertIn("min_hours_between_posts", self.problems(min_hours_between_posts=bad))

    def gaps(self, *items, now=None):
        m = load_manifest(write_manifest(self.dir, list(items), min_hours_between_posts={"facebook": 2}))
        return [(v.rule, v.posts) for v in check(planned_posts(m), m.rules, m.timezone, now)]

    def test_posts_closer_than_the_gap_are_reported(self):
        def fb(id, hhmm, **extra):
            return item(id, platform="facebook", scheduled=f"2026-12-15T{hhmm}", **extra)
        self.assertEqual(self.gaps(fb("a", "18:10"), fb("b", "19:00")), [("min_hours_between_posts", ("a", "b"))])
        late = datetime(2026, 12, 15, 20, 0, tzinfo=PARIS)
        self.assertEqual(self.gaps(fb("a", "18:10"), fb("b", "19:00"), now=late), [])
        self.assertEqual(self.gaps(fb("a", "17:00"), fb("b", "19:00")), [])
        self.assertEqual(self.gaps(fb("a", "18:10"), item("b", scheduled="2026-12-15T19:00")), [])
        self.assertEqual(self.gaps(fb("a", "18:10"), fb("b", "19:00", kind="story")), [])


if __name__ == "__main__":
    unittest.main()
