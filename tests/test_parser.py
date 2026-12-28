import unittest

from dialplan_sim.parser import DialplanError, parse

SAMPLE = """
; a comment
[globals]
GREETING=hello-world

[internal]
include => services
exten => 1000,1,Answer()
 same => n,Playback(${GREETING}) ; trailing comment
 same => n(done),Hangup()

exten => _2XXX,1,NoOp(hello, world)
 same => n,Dial(SIP/${EXTEN},20)

[services]
exten => 6000,1,Echo()
"""


class TestParser(unittest.TestCase):
    def test_basic_structure(self):
        plan = parse(SAMPLE)
        self.assertEqual(plan.globals, {"GREETING": "hello-world"})
        self.assertEqual(plan.context_names(), ["internal", "services"])
        internal = plan.contexts["internal"]
        self.assertEqual(internal.includes, ["services"])
        ext = internal.find_extension("1000")
        self.assertEqual(sorted(ext.steps), [1, 2, 3])
        self.assertEqual(ext.steps[1].app, "Answer")
        self.assertEqual(ext.steps[2].args, "${GREETING}")
        self.assertEqual(ext.labels, {"done": 3})

    def test_args_with_commas_are_kept(self):
        plan = parse(SAMPLE)
        step = plan.contexts["internal"].find_extension("_2XXX").steps[1]
        self.assertEqual(step.args, "hello, world")

    def test_same_with_explicit_priority(self):
        plan = parse("[c]\nexten => 1,1,Answer()\nsame => 5,Hangup()\n")
        self.assertEqual(
            sorted(plan.contexts["c"].find_extension("1").steps), [1, 5]
        )

    def test_duplicate_priority_warns_and_keeps_first(self):
        plan = parse(
            "[c]\nexten => 1,1,Answer()\nexten => 1,1,NoOp(second)\n"
        )
        self.assertTrue(any("duplicate priority" in w for w in plan.warnings))
        self.assertEqual(plan.contexts["c"].find_extension("1").steps[1].app,
                         "Answer")

    def test_unreachable_after_hangup_warns(self):
        plan = parse(
            "[c]\nexten => 1,1,Hangup()\n same => n,NoOp(never)\n"
            " same => n(labelled),NoOp(maybe)\n"
        )
        unreachable = [w for w in plan.warnings if "unreachable" in w]
        self.assertEqual(len(unreachable), 1)
        self.assertIn(",2", unreachable[0])

    def test_priority_gap_and_missing_start_warn(self):
        plan = parse("[c]\nexten => 1,2,Answer()\n same => 5,Hangup()\n")
        self.assertTrue(any("starts at priority 2" in w for w in plan.warnings))
        self.assertTrue(any("priority gap" in w for w in plan.warnings))

    def test_unknown_include_and_circular_include_warn(self):
        plan = parse(
            "[a]\ninclude => b\ninclude => missing\n"
            "[b]\ninclude => a\n"
        )
        self.assertTrue(any("unknown context [missing]" in w
                            for w in plan.warnings))
        self.assertTrue(any("circular include" in w for w in plan.warnings))

    def test_template_inheritance(self):
        plan = parse(
            "[base](!)\nexten => 1,1,Answer()\n"
            "[child](base)\nexten => 2,1,Hangup()\n"
        )
        self.assertEqual(plan.context_names(), ["child"])
        child = plan.contexts["child"]
        self.assertIsNotNone(child.find_extension("1"))
        self.assertIsNotNone(child.find_extension("2"))

    def test_hint_warns_but_does_not_break(self):
        plan = parse("[c]\nexten => 1,hint,SIP/1000\n"
                     "exten => 1,1,Dial(SIP/1000)\n")
        self.assertTrue(any("hint" in w for w in plan.warnings))
        self.assertEqual(sorted(plan.contexts["c"].find_extension("1").steps),
                         [1])

    def test_invalid_lines_raise_with_line_number(self):
        with self.assertRaises(DialplanError) as caught:
            parse("[c]\nexten => 1000,1\n")
        self.assertIn(":2:", str(caught.exception))
        with self.assertRaises(DialplanError):
            parse("[c]\nsame => n,Answer()\n")
        with self.assertRaises(DialplanError):
            parse("[c]\nexten => 1,n,Answer()\n")
        with self.assertRaises(DialplanError):
            parse("[c]\nexten => _[,1,Answer()\n")


if __name__ == "__main__":
    unittest.main()
