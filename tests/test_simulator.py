import unittest

from dialplan_sim.parser import parse
from dialplan_sim.simulator import evaluate_condition, simulate

PLAN = """
[globals]
GREETING=hello-world

[internal]
include => services
exten => 1000,1,Answer()
 same => n,Playback(${GREETING})
 same => n,Hangup()
exten => _2XXX,1,NoOp(from ${CALLERID(num)} to ${EXTEN})
 same => n,Set(DEST=${EXTEN})
 same => n,Dial(SIP/${DEST},20)
 same => n,GotoIf($[${DIALSTATUS}=ANSWER]?done)
 same => n,Playback(vm-nobodyavail)
 same => n(done),Hangup()
exten => 3000,1,Set(CHOICE=2)
 same => n,GotoIf($[${CHOICE}=1]?1000,1:6000,1)
 same => n,Hangup()
exten => _9.,1,AGI(check.agi,${EXTEN})
 same => n,NoOp(stripped ${EXTEN:1})
 same => n,Hangup()

[services]
exten => 6000,1,Echo()
 same => n,Hangup()
"""


class TestSimulator(unittest.TestCase):
    def setUp(self):
        self.plan = parse(PLAN)

    def test_exact_extension_trace_and_substitution(self):
        result = simulate(self.plan, "internal", "1000")
        self.assertEqual(result.status, "hungup")
        self.assertEqual([s.app for s in result.trace],
                         ["Answer", "Playback", "Hangup"])
        self.assertEqual(result.trace[1].args, "hello-world")
        self.assertEqual(result.variables["EXTEN"], "1000")
        self.assertEqual(result.variables["CONTEXT"], "internal")

    def test_pattern_dial_set_and_gotoif(self):
        result = simulate(self.plan, "internal", "2001",
                          variables={"CALLERID(num)": "1000"})
        self.assertEqual(result.status, "hungup")
        self.assertEqual(result.matched_extension, "_2XXX")
        self.assertEqual(result.trace[0].args, "from 1000 to 2001")
        self.assertEqual(result.variables["DEST"], "2001")
        self.assertEqual(result.variables["DIALSTATUS"], "ANSWER")
        apps = [s.app for s in result.trace]
        self.assertNotIn("Playback", apps)  # GotoIf jumped over it

    def test_preset_dialstatus_changes_branch(self):
        result = simulate(self.plan, "internal", "2001",
                          variables={"DIALSTATUS": "NOANSWER"})
        apps = [s.app for s in result.trace]
        self.assertIn("Playback", apps)
        self.assertEqual(result.status, "hungup")

    def test_include_and_goto_other_extension(self):
        # 6000 only exists in the included [services] context.
        direct = simulate(self.plan, "internal", "6000")
        self.assertEqual(direct.matched_context, "services")
        self.assertEqual(direct.status, "hungup")
        # GotoIf false branch jumps to 6000.
        via_menu = simulate(self.plan, "internal", "3000")
        self.assertEqual([s.app for s in via_menu.trace],
                         ["Set", "GotoIf", "Echo", "Hangup"])

    def test_agi_traced_and_substring(self):
        result = simulate(self.plan, "internal", "9123")
        self.assertEqual(result.trace[0].app, "AGI")
        self.assertIn("not executed", result.trace[0].note)
        self.assertEqual(result.trace[1].args, "stripped 123")

    def test_no_match_and_unknown_context(self):
        self.assertEqual(simulate(self.plan, "internal", "7777").status,
                         "no-match")
        self.assertEqual(simulate(self.plan, "nope", "1000").status, "error")

    def test_completed_without_hangup(self):
        plan = parse("[c]\nexten => 1,1,Answer()\n same => n,Wait(1)\n")
        result = simulate(plan, "c", "1")
        self.assertEqual(result.status, "completed")
        self.assertEqual(len(result.trace), 2)

    def test_loop_detection(self):
        plan = parse(
            "[c]\nexten => 1,1,NoOp(loop)\n same => n,Goto(1)\n"
        )
        result = simulate(plan, "c", "1")
        self.assertEqual(result.status, "loop")
        self.assertIn("loop detected", result.message)

    def test_loop_with_changing_variable_hits_max_steps(self):
        plan = parse(
            "[c]\nexten => 1,1,Set(N=0)\n"
            " same => n(loop),Set(N=${N}x)\n"
            " same => n,Goto(loop)\n"
        )
        result = simulate(plan, "c", "1", max_steps=10)
        self.assertEqual(result.status, "max-steps")
        self.assertEqual(len(result.trace), 10)

    def test_goto_forms(self):
        plan = parse(
            "[a]\nexten => 1,1,Goto(b,2,1)\n"
            "[b]\nexten => 2,1,Answer()\n same => n,Hangup()\n"
        )
        result = simulate(plan, "a", "1")
        self.assertEqual(result.status, "hungup")
        self.assertEqual(result.variables["CONTEXT"], "b")
        self.assertEqual(result.trace[-1].context, "b")
        missing = parse("[a]\nexten => 1,1,Goto(nowhere)\n")
        self.assertEqual(simulate(missing, "a", "1").status, "error")


class TestConditions(unittest.TestCase):
    def test_evaluate_condition(self):
        self.assertTrue(evaluate_condition("$[1=1]"))
        self.assertFalse(evaluate_condition("$[1=2]"))
        self.assertTrue(evaluate_condition("2>1"))
        self.assertTrue(evaluate_condition("abc=abc"))
        self.assertTrue(evaluate_condition("1=1&2=2"))
        self.assertFalse(evaluate_condition("1=2|2=3"))
        self.assertTrue(evaluate_condition("!0"))
        self.assertFalse(evaluate_condition(""))
        self.assertFalse(evaluate_condition("0"))
        self.assertTrue(evaluate_condition("ANSWER"))


if __name__ == "__main__":
    unittest.main()
