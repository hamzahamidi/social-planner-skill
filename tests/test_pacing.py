import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from social_planner.model import Rules
from social_planner.pacing import in_quiet_hours, ramp
from social_planner.state import State, replay

PARIS = ZoneInfo("Europe/Paris")
DAY0 = datetime(2026, 12, 1, 12, 0, tzinfo=PARIS)


def state_with(uploads=(), errors=()):
    s = State()
    s.meta_uploads = [{"ts": DAY0 + timedelta(days=d), "session": "s", "item": f"i{d}", "platform": "instagram"}
                      for d in uploads]
    s.meta_errors = [DAY0 + timedelta(days=d) for d in errors]
    return s


class RampTests(unittest.TestCase):
    def test_no_uploads_start_cap(self):
        r = ramp(State(), Rules(), DAY0)
        self.assertEqual((r.cap, r.clean_days, r.baseline), (10, 0, None))

    def test_ramp_after_seven_days_with_uploads(self):
        s = state_with(uploads=range(14))
        self.assertEqual(ramp(s, Rules(), DAY0 + timedelta(days=7)).cap, 12)
        self.assertEqual(ramp(s, Rules(), DAY0 + timedelta(days=14)).cap, 14)
        at_ceiling = ramp(s, Rules(), DAY0 + timedelta(days=30))
        self.assertEqual((at_ceiling.cap, at_ceiling.next_step), (14, None))

    def test_idle_days_do_not_raise_the_cap(self):
        r = ramp(state_with(uploads=[0]), Rules(), DAY0 + timedelta(days=30))
        self.assertEqual((r.cap, r.clean_days), (10, 1))

    def test_next_step_is_the_earliest_date(self):
        r = ramp(state_with(uploads=[0, 1, 2]), Rules(), DAY0 + timedelta(days=3))
        self.assertEqual((r.cap, r.next_step), (10, DAY0 + timedelta(days=7)))
        r = ramp(state_with(uploads=[0]), Rules(), DAY0 + timedelta(days=3))
        self.assertEqual(r.next_step, DAY0 + timedelta(days=9))

    def test_error_resets(self):
        s = state_with(uploads=[0, 1, 2] + list(range(11, 18)), errors=[10])
        r = ramp(s, Rules(), DAY0 + timedelta(days=12))
        self.assertEqual((r.cap, r.clean_days), (10, 1))
        self.assertEqual(ramp(s, Rules(), DAY0 + timedelta(days=18)).cap, 12)

    def test_error_first_record(self):
        s = state_with(errors=[2])
        self.assertEqual(ramp(s, Rules(), DAY0 + timedelta(days=9)).baseline, DAY0 + timedelta(days=2))


class RampResetTests(unittest.TestCase):
    def errors_after(self, **record):
        entry = {"cmd": "record", "ts": "2026-12-15T01:16:31+01:00", "item": "x", "platform": "facebook",
                 "result": "error", **record}
        return replay([entry]).meta_errors

    def test_an_old_link_limit_entry_without_a_class_does_not_reset(self):
        self.assertEqual(self.errors_after(code="fb-link-limit", message="You've used all 8 of your Facebook "
                                           "links this month. Your limit resets January 1"), [])

    def test_restriction_and_unknown_reset(self):
        self.assertEqual(len(self.errors_after(code="1390008")), 1)
        self.assertEqual(len(self.errors_after(message="Something went wrong")), 1)
        self.assertEqual(len(self.errors_after(**{"class": "content-rejected"})), 1)

    def test_composer_auth_and_transient_do_not_reset(self):
        for name in ("composer-refused", "auth", "transient"):
            self.assertEqual(self.errors_after(**{"class": name}), [], name)


class QuietHoursTests(unittest.TestCase):
    def at(self, hhmm):
        return datetime(2026, 12, 20, int(hhmm[:2]), int(hhmm[3:]), tzinfo=PARIS)

    def test_default_quiet_hours(self):
        rules = Rules()
        self.assertEqual([in_quiet_hours(rules, PARIS, self.at(t)) for t in ("06:59", "07:00", "00:00")],
                         [True, False, True])

    def test_quiet_hours_wrapping_midnight(self):
        rules = Rules(quiet_hours={"start": "22:00", "end": "06:00"})
        self.assertEqual([in_quiet_hours(rules, PARIS, self.at(t)) for t in ("23:30", "05:59", "06:00", "21:59")],
                         [True, True, False, False])

    def test_quiet_hours_off(self):
        self.assertFalse(in_quiet_hours(Rules(quiet_hours=None), PARIS, self.at("03:00")))


if __name__ == "__main__":
    unittest.main()
