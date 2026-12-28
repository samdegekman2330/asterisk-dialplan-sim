import unittest

from dialplan_sim.pattern import Pattern, PatternError, best_match


class FakeExtension:
    def __init__(self, raw):
        self.pattern = Pattern.parse(raw)
        self.raw = raw


def best(raws, dialled):
    match = best_match([FakeExtension(r) for r in raws], dialled)
    return match.raw if match else None


class TestMatching(unittest.TestCase):
    def test_exact(self):
        pattern = Pattern.parse("1000")
        self.assertTrue(pattern.matches("1000"))
        self.assertFalse(pattern.matches("1001"))
        self.assertFalse(pattern.matches("100"))

    def test_exact_special_extensions(self):
        self.assertTrue(Pattern.parse("s").matches("s"))
        self.assertTrue(Pattern.parse("i").matches("i"))
        self.assertTrue(Pattern.parse("*97").matches("*97"))

    def test_x_z_n(self):
        self.assertTrue(Pattern.parse("_X").matches("0"))
        self.assertTrue(Pattern.parse("_Z").matches("1"))
        self.assertFalse(Pattern.parse("_Z").matches("0"))
        self.assertTrue(Pattern.parse("_N").matches("2"))
        self.assertFalse(Pattern.parse("_N").matches("1"))
        self.assertFalse(Pattern.parse("_N").matches("0"))

    def test_character_class_and_range(self):
        pattern = Pattern.parse("_[1-35]XX")
        self.assertTrue(pattern.matches("200"))
        self.assertTrue(pattern.matches("500"))
        self.assertFalse(pattern.matches("400"))
        self.assertTrue(Pattern.parse("_[abc]").matches("b"))
        self.assertFalse(Pattern.parse("_[abc]").matches("d"))

    def test_dot_is_one_or_more(self):
        pattern = Pattern.parse("_9.")
        self.assertTrue(pattern.matches("91"))
        self.assertTrue(pattern.matches("912345"))
        self.assertFalse(pattern.matches("9"))

    def test_bang_is_zero_or_more(self):
        pattern = Pattern.parse("_9!")
        self.assertTrue(pattern.matches("9"))
        self.assertTrue(pattern.matches("9123"))
        self.assertFalse(Pattern.parse("_X!").matches(""))

    def test_literal_star_and_hash_in_pattern(self):
        self.assertTrue(Pattern.parse("_*XX").matches("*42"))
        self.assertTrue(Pattern.parse("_#X").matches("#7"))

    def test_invalid_patterns(self):
        for raw in ("", "_", "_[", "_[]", "_[9-1]"):
            with self.assertRaises(PatternError, msg=raw):
                Pattern.parse(raw)


class TestPrecedence(unittest.TestCase):
    def test_exact_beats_pattern(self):
        self.assertEqual(best(["_2XXX", "2001"], "2001"), "2001")
        self.assertEqual(best(["2001", "_2XXX"], "2001"), "2001")

    def test_literal_beats_wildcard_classes(self):
        self.assertEqual(best(["_2XXX", "_20XX", "_200X"], "2001"), "_200X")

    def test_n_beats_z_beats_x(self):
        self.assertEqual(best(["_X", "_Z", "_N"], "5"), "_N")
        self.assertEqual(best(["_X", "_Z", "_N"], "1"), "_Z")
        self.assertEqual(best(["_X", "_Z", "_N"], "0"), "_X")

    def test_smaller_class_beats_larger(self):
        self.assertEqual(best(["_[0-9]", "_[2-9]", "_[2-5]"], "3"), "_[2-5]")

    def test_fixed_length_beats_dot_and_bang(self):
        self.assertEqual(best(["_9.", "_9XX"], "912"), "_9XX")
        self.assertEqual(best(["_X!", "_X"], "5"), "_X")
        self.assertEqual(best(["_X.", "_XX"], "55"), "_XX")

    def test_no_match(self):
        self.assertIsNone(best(["1000", "_2XXX"], "3000"))


if __name__ == "__main__":
    unittest.main()
