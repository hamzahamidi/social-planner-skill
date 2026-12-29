import tempfile
import unittest
from pathlib import Path

from social_planner import gate, weekly
from social_planner.gate import Refusal
from social_planner.log import stamp
from social_planner.manifest import load_manifest
from social_planner.state import replay
from tests.helpers import FakeClock, item, write_manifest


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        items = [item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"Caption {n}") for n in range(6)]
        items += [item("yt", platform="youtube", scheduled="2026-12-30T19:00", caption="Desc", title="Title")]
        self.manifest = load_manifest(write_manifest(self.dir, items))
        self.clock = FakeClock()
        self.entries = []

    def tearDown(self):
        self.tmp.cleanup()

    @property
    def state(self):
        return replay(self.entries)

    def apply(self, entry):
        self.entries.append(stamp(entry, self.clock.now()))
        return entry

    def start(self):
        return self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))

    def end(self):
        return self.apply(gate.session_end(self.state, self.clock.now()))

    def next(self, platform=None, item_id=None):
        return self.apply(gate.next_item(self.manifest, self.state, self.clock.now(), platform, item_id))

    def record(self, item_id, result="uploaded", readback=None, **kw):
        if readback is None and result in ("uploaded", "caption-fixed"):
            readback = self.manifest.by_id(item_id).caption
        return self.apply(gate.record(self.manifest, self.state, item_id, result, self.clock.now(),
                                      readback=readback, platform_id=kw.get("platform_id"), code=kw.get("code"),
                                      message=kw.get("message"), owner_approved=kw.get("owner_approved", False)))

    def upload_one(self):
        issued = self.next()
        self.record(issued["item"])
        self.clock.advance(120)
        return issued["item"]

    def assertRefused(self, fn, text):
        with self.assertRaises(Refusal) as ctx:
            fn()
        self.assertIn(text, ctx.exception.reason)

    def test_the_ninth_link_post_in_a_month_is_refused(self):
        items = [item(f"fb{n}", platform="facebook", caption=f"F{n} https://example.org/{n}",
                      link=f"https://example.org/{n}", scheduled=f"2026-12-{15 + n}T19:00") for n in range(9)]
        items.append(item("plain", platform="facebook", caption="no link", scheduled="2026-12-29T19:00"))
        self.manifest = load_manifest(write_manifest(self.dir, items, link_quota={"facebook": 8},
                                                     meta_uploads_per_session=20, meta_uploads_per_24h=20,
                                                     meta_uploads_ceiling_24h=20, meta_ceiling_reason="test",
                                                     meta_uploads_per_platform_24h=20))
        self.start()
        for n in range(8):
            self.record(self.next(item_id=f"fb{n}")["item"])
            self.clock.advance(120)
        self.assertRefused(lambda: self.next(item_id="fb8"),
                           "facebook link quota of 8 for 2026-12 reached (facebook.link_posts_month, observed, web path)")
        self.assertEqual(self.next(item_id="plain")["item"], "plain")

    def test_stories_with_a_link_do_not_use_the_link_quota(self):
        items = [item(f"s{n}", platform="facebook", kind="story", caption=f"story {n}", render=f"s{n}.mp4",
                      link="https://example.org", scheduled=f"2026-12-{15 + n}T19:00") for n in range(9)]
        items.append(item("post", platform="facebook", caption="post https://example.org",
                          link="https://example.org", scheduled="2026-12-29T19:00"))
        self.manifest = load_manifest(write_manifest(self.dir, items, link_quota={"facebook": 1},
                                                     meta_uploads_per_session=20, meta_uploads_per_24h=20,
                                                     meta_uploads_ceiling_24h=20, meta_ceiling_reason="test",
                                                     meta_uploads_per_platform_24h=20))
        for n in range(10):
            self.clock.advance(86400)
            self.start()
            self.record(self.next()["item"])
            self.end()

    def test_link_quota_is_off_unless_the_owner_sets_it(self):
        self.manifest = load_manifest(write_manifest(self.dir, [item("fb0", platform="facebook", caption="x",
                                                                     link="https://example.org")]))
        self.start()
        self.assertEqual(self.next()["item"], "fb0")

    def test_an_item_expires_at_the_minute(self):
        self.manifest = load_manifest(write_manifest(self.dir, [
            item("old", scheduled="2026-12-20T19:00", caption="O", expires="2026-12-14T10:01"),
            item("new", scheduled="2026-12-21T19:00", caption="N")]))
        self.start()
        self.clock.advance(59)
        self.assertEqual(self.next(item_id="old")["item"], "old")
        self.entries.pop()
        self.clock.advance(1)
        self.assertRefused(lambda: self.next(item_id="old"), "old expired at 2026-12-14T10:01:00+01:00")
        self.assertEqual(self.next()["item"], "new")

    def test_next_needs_open_session_for_meta(self):
        self.assertRefused(self.next, "no open session")

    def test_next_item_skips_earlier_pending_items(self):
        self.start()
        self.assertEqual(self.next(item_id="ig3")["item"], "ig3")

    def test_next_item_keeps_every_meta_rule(self):
        self.assertRefused(lambda: self.next(item_id="ig3"), "no open session")
        self.start()
        self.record(self.next(item_id="ig3")["item"])
        self.assertRefused(lambda: self.next(item_id="ig4"), "wait 120 s after the last Meta upload")

    def test_next_item_refuses_unknown_verified_past_or_other_platform(self):
        self.start()
        self.assertRefused(lambda: self.next(item_id="nope"), "unknown item nope")
        self.record(self.next(item_id="ig3")["item"])
        self.clock.advance(120)
        self.assertRefused(lambda: self.next(item_id="ig3"), "ig3 is submitted_ok")
        self.assertRefused(lambda: self.next(platform="youtube", item_id="ig4"), "ig4 is on instagram, not youtube")
        self.clock.advance(5 * 24 * 3600)
        self.assertRefused(lambda: self.next(item_id="ig0"), "ig0 was scheduled for a time that has passed")

    def test_three_per_session_then_refused(self):
        self.start()
        self.assertEqual([self.upload_one() for _ in range(3)], ["ig0", "ig1", "ig2"])
        self.assertRefused(self.next, "session cap of 3 Meta uploads reached")

    def test_gap_120_seconds(self):
        self.start()
        self.record(self.next()["item"])
        self.clock.advance(119)
        self.assertRefused(self.next, "wait 1 s after the last Meta upload")
        self.clock.advance(1)
        self.assertEqual(self.next()["item"], "ig1")

    def pauses(self, **rules):
        """The seconds next waits for after each upload, read from its own refusals."""
        self.use([item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"I{n}") for n in range(10)],
                 meta_uploads_per_session=20, meta_uploads_per_platform_24h=20, **rules)
        self.start()
        waits = []
        for n in range(8):
            self.record(self.next(item_id=f"ig{n}")["item"])
            waited = 0
            while True:
                try:
                    gate.next_item(self.manifest, self.state, self.clock.now(), None, f"ig{n + 1}")
                    break
                except Refusal as refused:
                    self.assertIn("after the last Meta upload", refused.reason)
                    step = int(refused.reason.split()[1])
                    waited += step
                    self.clock.advance(step)
            waits.append(waited)
        return waits

    def test_a_random_pause_is_added_to_the_gap_and_never_shortens_it(self):
        waits = self.pauses(meta_gap_seconds=120, meta_gap_random_seconds=300)
        self.assertTrue(all(120 <= w <= 420 for w in waits), waits)
        self.assertGreater(len(set(waits)), 4, waits)

    def test_without_the_random_rule_the_gap_is_fixed(self):
        self.assertEqual(set(self.pauses(meta_gap_seconds=120)), {120})

    def test_asking_again_does_not_draw_a_new_pause(self):
        self.use([item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"I{n}") for n in range(3)],
                 meta_gap_random_seconds=300)
        self.start()
        self.record(self.next()["item"])
        seen = set()
        for _ in range(5):
            with self.assertRaises(Refusal) as ctx:
                self.next()
            seen.add(ctx.exception.reason)
        self.assertEqual(len(seen), 1, seen)

    def test_an_error_waits_for_the_plain_gap_only(self):
        self.use([item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"I{n}") for n in range(3)],
                 meta_gap_random_seconds=300)
        self.start()
        issued = self.next()["item"]
        self.entries.append(stamp({"cmd": "record", "item": issued, "platform": "instagram", "result": "error",
                                   "class": "rejected", "outcome": "unknown", "counts": True}, self.clock.now()))
        self.assertRefused(lambda: self.next(item_id="ig1"), "wait 120 s after the last Meta upload")

    def test_next_allowed_waits_for_the_random_pause(self):
        self.use([item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"I{n}") for n in range(3)],
                 meta_gap_random_seconds=300)
        self.start()
        self.record(self.next()["item"])
        allowed = weekly.next_allowed(self.state, self.manifest.rules, self.manifest.timezone, self.clock.now())
        self.clock.advance((allowed - self.clock.now()).total_seconds())
        self.assertEqual(self.next()["item"], "ig1")

    def use(self, items, **rules):
        self.manifest = load_manifest(write_manifest(self.dir, items, **rules))

    def test_platform_cap(self):
        self.use([item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"I{n}") for n in range(3)]
                 + [item("fb0", platform="facebook", scheduled="2026-12-25T19:00", caption="F")],
                 meta_uploads_per_platform_24h=2)
        self.start()
        self.upload_one()
        self.upload_one()
        self.assertRefused(lambda: self.next(item_id="ig2"), "instagram cap of 2")
        self.assertEqual(self.next(item_id="fb0")["item"], "fb0")

    def test_quiet_hours_refuse_meta_only(self):
        self.clock = FakeClock("2026-12-14T02:00:00+01:00")
        self.start()
        self.assertRefused(self.next, "quiet hours until 07:00")
        self.assertEqual(self.next(platform="youtube")["item"], "yt")

    def test_cap_uses_ramp(self):
        items = [item(f"{p}{n}", platform=p, scheduled=f"2026-12-{24 + n // 3}T19:{10 + n:02d}", caption=f"{p}{n}")
                 for p in ("instagram", "facebook") for n in range(8)]
        items += [item(f"warm{n}", scheduled=f"2026-12-{14 + n}T19:00", caption=f"warm{n}") for n in range(7)]
        self.use(items)
        for n in range(7):
            self.start()
            self.record(self.next(item_id=f"warm{n}")["item"])
            self.end()
            self.clock.advance(86400)
        done = 0
        refusal = None
        while refusal is None:
            self.start()
            for _ in range(3):
                try:
                    self.upload_one()
                    done += 1
                except Refusal as caught:
                    refusal = caught.reason
                    break
            self.end()
            self.clock.advance(3600)
        self.assertEqual(done, 12)
        self.assertIn("24 h cap of 12", refusal)

    def test_24h_cap_counts_errors_across_sessions(self):
        m = load_manifest(write_manifest(self.dir, [item(f"i{n}", scheduled="2026-12-20T19:00", caption=f"C{n}")
                                                    for n in range(12)], meta_uploads_per_24h=4))
        self.manifest = m
        self.start()
        self.upload_one()
        self.record(self.next()["item"], result="error", code="500")
        self.apply(gate.unblock(self.state, "owner checked: nothing was saved", "unknown"))
        self.clock.advance(120)
        self.end()
        self.clock.advance(3600)
        self.start()
        self.upload_one()
        self.upload_one()
        self.assertRefused(self.next, "24 h cap of 4 Meta uploads reached")

    def test_session_break_60_minutes_and_block_survives(self):
        self.start()
        self.record(self.next()["item"], result="error", code="1390008")
        self.end()
        self.clock.advance(59 * 60)
        self.assertRefused(self.start, "next session allowed at")
        self.clock.advance(60)
        self.start()
        self.assertRefused(self.next, "blocked: restriction on ig0")

    def test_restriction_blocks_meta_not_youtube(self):
        self.start()
        self.record(self.next()["item"], result="error", code="1390008")
        self.clock.advance(600)
        self.assertRefused(self.next, "blocked: restriction")
        self.assertEqual(self.next(platform="youtube")["item"], "yt")

    def test_mismatch_blocks_all_then_caption_fixed_clears(self):
        self.start()
        entry = self.record(self.next()["item"], readback="Wrong text")
        self.assertFalse(entry["matched"])
        self.clock.advance(600)
        self.assertRefused(lambda: self.next(platform="youtube"), "blocked: caption-mismatch on ig0")
        fixed = self.record("ig0", result="caption-fixed")
        self.assertTrue(fixed["matched"])
        self.assertIn("ig0", self.state.verified)
        self.assertEqual(self.next()["item"], "ig1")

    def test_pending_must_be_recorded_before_next(self):
        self.start()
        self.next()
        self.clock.advance(600)
        self.assertRefused(self.next, "item ig0 is still pending")
        self.assertRefused(lambda: self.record("ig1"), "was not issued")

    def test_truncated_or_missing_readback_refused(self):
        self.start()
        self.next()
        self.assertRefused(lambda: self.record("ig0", readback="Caption… more"), "truncated")
        self.assertRefused(lambda: gate.record(self.manifest, self.state, "ig0", "uploaded", self.clock.now(),
                                               None, None, None, None, False), "readback")

    def test_draft_deleted_needs_owner_approved(self):
        self.assertRefused(lambda: self.record("ig0", result="draft-deleted", platform_id="OLD"), "owner")
        entry = self.record("ig0", result="draft-deleted", platform_id="OLD", owner_approved=True)
        self.assertTrue(entry["owner_approved"])

    def test_youtube_title_and_description_readback(self):
        self.assertEqual(self.next(platform="youtube")["item"], "yt")
        entry = self.record("yt", readback="Title\n\nDesc")
        self.assertTrue(entry["matched"])

    def test_unblock_needs_reason_and_block(self):
        self.assertRefused(lambda: gate.unblock(self.state, "owner said so", None), "no active block")
        self.start()
        self.record(self.next()["item"], result="error", code="368")
        self.assertRefused(lambda: gate.unblock(self.state, " ", None), "reason")
        self.assertRefused(lambda: gate.unblock(self.state, "owner cleared it on 14 Dec", None), "--kind")
        self.assertRefused(lambda: gate.unblock(self.state, "owner", "caption-mismatch"), "no caption-mismatch")
        self.apply(gate.unblock(self.state, "owner cleared it on 14 Dec", "restriction"))
        self.assertEqual(self.state.blocks, [])

    def test_unblock_without_kind_lifts_a_lone_caption_mismatch(self):
        self.start()
        self.record(self.next()["item"], readback="Something else")
        self.apply(gate.unblock(self.state, "owner accepts", None))
        self.assertEqual(self.state.blocks, [])

    def test_block_message_without_a_code_restricts(self):
        self.start()
        entry = self.record(self.next()["item"], result="error", code="temporarily-blocked")
        self.assertEqual(entry["block"]["kind"], "restriction")

    def test_owner_deleting_a_mismatched_upload_lets_the_item_go_again(self):
        self.start()
        first = self.next()["item"]
        self.record(first, readback="Something else", platform_id="P1")
        self.record(first, result="draft-deleted", platform_id="OLD", owner_approved=True)
        self.apply(gate.unblock(self.state, "owner deleted it", "caption-mismatch"))
        self.clock.advance(120)
        self.assertRefused(lambda: gate.next_item(self.manifest, self.state, self.clock.now(), item_id=first),
                           "uploaded as P1")
        self.record(first, result="draft-deleted", platform_id="P1", owner_approved=True)
        self.assertEqual(self.next()["item"], first)

    def test_past_items_are_skipped(self):
        self.clock.current = self.clock.current.replace(day=16, hour=20)
        self.start()
        self.assertEqual(self.next()["item"], "ig2")

    def test_caption_fixed_needs_a_mismatch_block_on_that_item(self):
        self.start()
        self.next()
        self.assertRefused(lambda: self.record("ig0", result="caption-fixed"), "no caption-mismatch block on ig0")
        self.assertRefused(lambda: self.record("ig5", result="caption-fixed"), "no caption-mismatch block on ig5")

    def test_caption_fixed_mismatch_keeps_block(self):
        self.start()
        self.record(self.next()["item"], readback="Wrong text")
        entry = self.record("ig0", result="caption-fixed", readback="Still wrong")
        self.assertFalse(entry["matched"])
        self.assertEqual([b["kind"] for b in self.state.blocks], ["caption-mismatch"])

    def test_session_end_refused_while_pending(self):
        self.start()
        self.next()
        self.assertRefused(self.end, "item ig0 is still pending")

    def test_break_counts_from_last_meta_upload_of_any_session(self):
        self.start()
        self.upload_one()
        self.end()
        self.clock.advance(60)
        self.assertRefused(self.start, "next session allowed at")

    def test_caption_ending_in_ellipsis_verifies(self):
        m = load_manifest(write_manifest(self.dir, [item("e", caption="Wait for it\u2026", scheduled="2026-12-20T19:00")]))
        self.manifest = m
        self.start()
        self.next()
        entry = self.record("e", readback="Wait for it\u2026")
        self.assertTrue(entry["matched"])


if __name__ == "__main__":
    unittest.main()
