import unittest

from social_planner.captions import compare, looks_truncated, normalise


class CaptionTests(unittest.TestCase):
    def test_nbsp_variants_equal(self):
        self.assertTrue(compare("119 %", "119 %", "instagram"))
        self.assertTrue(compare("a :", "a :", "facebook"))

    def test_crlf_and_runs_collapse(self):
        self.assertEqual(normalise("a\r\n\r\n\r\nb  c "), "a\n\nb c")

    def test_nfc(self):
        self.assertTrue(compare("été", "été", "youtube"))

    def test_x_urls_placeholder(self):
        self.assertTrue(compare("see https://youtu.be/x", "see https://t.co/abc", "x"))
        self.assertFalse(compare("see https://youtu.be/x", "see https://t.co/abc", "instagram"))

    def test_truncation_markers(self):
        self.assertTrue(looks_truncated("text… more"))
        self.assertTrue(looks_truncated("text..."))
        self.assertTrue(looks_truncated("Some text See more"))
        self.assertTrue(looks_truncated("Du texte Voir plus"))
        self.assertFalse(looks_truncated("text."))
        self.assertFalse(looks_truncated("Want to know more"))

    def test_single_newlines_kept(self):
        self.assertFalse(compare("line one\nline two", "line one line two", "instagram"))


if __name__ == "__main__":
    unittest.main()
