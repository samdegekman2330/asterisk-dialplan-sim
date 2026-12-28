"""Step-by-step simulation of a parsed dialplan.

The simulator never executes real telephony actions: ``Dial``,
``Playback``, ``AGI`` and friends are recorded as trace steps only.
``Set``, ``Goto`` and ``GotoIf`` are actually interpreted so control
flow and variable substitution behave like Asterisk's.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .parser import Dialplan, Extension, Step, split_top_level
from .pattern import best_match

#: Applications that are traced but have no simulated side effect.
TRACE_ONLY_APPS = {
    "answer", "playback", "wait", "noop", "agi", "dial", "ringing",
    "progress", "voicemail", "voicemailmain", "saydigits", "saynumber",
    "read", "background", "queue", "confbridge", "meetme", "record",
    "monitor", "mixmonitor", "echo", "milliwatt", "congestion",
    "busy", "gotoiftime", "execif", "gosub", "return", "macro",
}

_VAR_RE = re.compile(r"\$\{([^{}]+)\}")


@dataclass
class TraceStep:
    number: int
    context: str
    extension: str  # the dialled digits currently in ${EXTEN}
    matched: str  # raw extension/pattern that matched, e.g. "_2XXX"
    priority: int
    label: str | None
    app: str
    args: str  # after variable substitution
    note: str = ""

    def render(self) -> str:
        label = f"({self.label})" if self.label else ""
        line = (
            f"{self.number:>3}. [{self.context}] {self.matched},"
            f"{self.priority}{label} {self.app}({self.args})"
        )
        if self.note:
            line += f"  -- {self.note}"
        return line


@dataclass
class SimulationResult:
    status: str  # hungup | completed | no-match | loop | max-steps | error
    trace: list = field(default_factory=list)
    variables: dict = field(default_factory=dict)
    message: str = ""
    matched_context: str | None = None
    matched_extension: str | None = None

    @property
    def ok(self) -> bool:
        return self.status in ("hungup", "completed")


class Simulator:
    def __init__(self, plan: Dialplan, variables: dict | None = None,
                 max_steps: int = 100):
        self.plan = plan
        self.max_steps = max_steps
        self.variables: dict = dict(plan.globals)
        if variables:
            self.variables.update(variables)

    # -- variable handling -------------------------------------------------

    def substitute(self, text: str) -> str:
        """Expand ``${VAR}`` / ``${FUNC(arg)}`` references (repeatedly,
        so nested references resolve). Unknown variables become empty,
        as in Asterisk."""
        for _ in range(10):
            if "${" not in text:
                break
            new = _VAR_RE.sub(lambda m: self._lookup(m.group(1).strip()), text)
            if new == text:
                break
            text = new
        return text

    def _lookup(self, name: str) -> str:
        """Look up a variable, honouring ``${VAR:offset[:length]}``
        substring syntax (a negative offset counts from the end)."""
        if ":" in name and "(" not in name.split(":", 1)[0]:
            base, _, spec = name.partition(":")
            value = self.variables.get(base.strip(), "")
            parts = spec.split(":")
            try:
                offset = int(parts[0]) if parts[0] else 0
                length = int(parts[1]) if len(parts) > 1 and parts[1] else None
            except ValueError:
                return value
            start = offset if offset >= 0 else max(0, len(value) + offset)
            if length is None:
                return value[start:]
            return value[start : start + length]
        return self.variables.get(name, "")

    # -- extension lookup --------------------------------------------------

    def _candidates(self, context_name: str) -> list:
        """Extensions visible from *context_name*: its own first, then
        included contexts in order (transitively, cycle-safe)."""
        ordered: list = []
        seen_contexts: set = set()

        def visit(name: str) -> None:
            if name in seen_contexts:
                return
            seen_contexts.add(name)
            ctx = self.plan.contexts.get(name)
            if ctx is None or ctx.is_template:
                return
            ordered.extend(ctx.extensions)
            for include in ctx.includes:
                visit(include)

        visit(context_name)
        return ordered

    def lookup(self, context_name: str, extension: str):
        """Best-matching :class:`Extension` for *extension*, or None."""
        return best_match(self._candidates(context_name), extension)

    # -- main loop ----------------------------------------------------------

    def run(self, context: str, dialled: str) -> SimulationResult:
        result = SimulationResult(status="error", variables=self.variables)
        if context not in self.plan.contexts:
            result.message = f"context [{context}] does not exist"
            return result

        self.variables.setdefault("CALLERID(num)", "")
        self.variables.setdefault("CALLERID(name)", "")
        self.variables.setdefault("CHANNEL", "simulated-channel")

        current_context = context
        current_exten = dialled
        extension = self.lookup(current_context, current_exten)
        if extension is None:
            result.status = "no-match"
            result.message = (
                f"no extension in [{context}] (or its includes) matches "
                f"{dialled!r}"
            )
            return result
        result.matched_context = extension.context
        result.matched_extension = extension.raw
        priority = 1

        seen_states: dict = {}
        while True:
            if len(result.trace) >= self.max_steps:
                result.status = "max-steps"
                result.message = (
                    f"stopped after {self.max_steps} steps "
                    f"(possible loop; raise --max-steps if this is expected)"
                )
                return result

            step = extension.steps.get(priority)
            if step is None:
                result.status = "completed"
                result.message = (
                    f"no priority {priority} for [{extension.context}] "
                    f"{extension.raw}; call ends"
                )
                return result

            self.variables["EXTEN"] = current_exten
            self.variables["CONTEXT"] = current_context
            self.variables["PRIORITY"] = str(priority)

            # Loop detection: revisiting the exact same step with the
            # exact same variables can never make progress, because the
            # simulator is deterministic.
            state = (
                extension.context, extension.raw, priority,
                tuple(sorted(self.variables.items())),
            )
            if state in seen_states:
                result.status = "loop"
                result.message = (
                    f"loop detected: [{extension.context}] {extension.raw},"
                    f"{priority} revisited with unchanged variables "
                    f"(first seen at step {seen_states[state]})"
                )
                return result
            seen_states[state] = len(result.trace) + 1

            args = self.substitute(step.args)
            trace_step = TraceStep(
                number=len(result.trace) + 1,
                context=extension.context,
                extension=current_exten,
                matched=extension.raw,
                priority=priority,
                label=step.label,
                app=step.app,
                args=args,
            )
            result.trace.append(trace_step)

            app = step.app.lower()
            next_priority = priority + 1

            if app == "hangup":
                result.status = "hungup"
                result.message = "Hangup reached; call ends"
                return result
            if app == "set":
                trace_step.note = self._do_set(args)
            elif app == "dial":
                # A real Dial blocks and reports an outcome; simulate a
                # successful answer unless the caller preset DIALSTATUS.
                self.variables.setdefault("DIALSTATUS", "ANSWER")
                trace_step.note = (
                    f"simulated dial, DIALSTATUS={self.variables['DIALSTATUS']}"
                )
            elif app == "agi":
                trace_step.note = "AGI script not executed (trace only)"
            elif app == "goto":
                target = self._resolve_goto(
                    args, current_context, current_exten, extension
                )
                if target is None:
                    result.status = "error"
                    result.message = f"Goto target not found: {args!r}"
                    trace_step.note = result.message
                    return result
                current_context, current_exten, extension, priority = target
                trace_step.note = (
                    f"jump to [{extension.context}] {extension.raw},{priority}"
                )
                continue
            elif app == "gotoif":
                outcome = self._do_gotoif(
                    args, current_context, current_exten, extension
                )
                if outcome is None:
                    trace_step.note = "condition false / no target; continuing"
                elif outcome == "error":
                    result.status = "error"
                    result.message = f"GotoIf target not found: {args!r}"
                    trace_step.note = result.message
                    return result
                else:
                    current_context, current_exten, extension, priority = outcome
                    trace_step.note = (
                        f"jump to [{extension.context}] "
                        f"{extension.raw},{priority}"
                    )
                    continue
            elif app not in TRACE_ONLY_APPS:
                trace_step.note = "unknown application; traced only"

            priority = next_priority

    # -- application helpers ------------------------------------------------

    def _do_set(self, args: str) -> str:
        notes = []
        for assignment in split_top_level(args):
            if "=" not in assignment:
                continue
            name, _, value = assignment.partition("=")
            name = name.strip()
            value = value.strip()
            # Set(GLOBAL(NAME)=value) and Set(LOCAL(NAME)=value) both
            # simply set NAME in this simulator.
            wrapper = re.match(r"^(?:GLOBAL|LOCAL)\((.+)\)$", name, re.IGNORECASE)
            if wrapper:
                name = wrapper.group(1).strip()
            self.variables[name] = value
            notes.append(f"{name}={value}")
        return "; ".join(notes)

    def _resolve_goto(self, dest: str, context: str, exten: str,
                      extension: Extension):
        """Resolve a Goto destination to (context, exten, Extension, prio).

        Accepted forms: ``label``, ``priority``, ``exten,priority``,
        ``exten,label``, ``context,exten,priority``,
        ``context,exten,label``.
        """
        parts = [p.strip() for p in split_top_level(dest)]
        if len(parts) == 1:
            target_context, target_exten, target_prio = context, exten, parts[0]
            target_extension = extension
        elif len(parts) == 2:
            target_context, target_exten, target_prio = context, parts[0], parts[1]
            target_extension = self.lookup(target_context, target_exten)
        elif len(parts) >= 3:
            target_context, target_exten, target_prio = parts[0], parts[1], parts[2]
            target_extension = self.lookup(target_context, target_exten)
        else:  # pragma: no cover - split never returns empty list
            return None
        if target_extension is None:
            return None
        if target_prio.isdigit():
            priority = int(target_prio)
        else:
            priority = target_extension.labels.get(target_prio)
            if priority is None:
                return None
        if priority not in target_extension.steps:
            return None
        return target_context, target_exten, target_extension, priority

    def _do_gotoif(self, args: str, context: str, exten: str,
                   extension: Extension):
        """Returns a goto target tuple, None (fall through) or 'error'."""
        # GotoIf(condition?dest-if-true[:dest-if-false])
        if "?" not in args:
            return "error"
        condition, _, destinations = args.partition("?")
        true_dest, _, false_dest = destinations.partition(":")
        if evaluate_condition(condition):
            dest = true_dest.strip()
        else:
            dest = false_dest.strip()
        if not dest:
            return None
        target = self._resolve_goto(dest, context, exten, extension)
        return target if target is not None else "error"


def evaluate_condition(condition: str) -> bool:
    """Evaluate a GotoIf condition after variable substitution.

    Supports ``$[...]`` wrapping, comparisons (``=``, ``!=``, ``<``,
    ``>``, ``<=``, ``>=``), ``&`` / ``|`` combinations, leading ``!``
    negation, and plain truthiness (empty, ``0`` and ``false`` are
    false; anything else is true). Numeric comparison is used when
    both sides look like numbers.
    """
    condition = condition.strip()
    if condition.startswith("$[") and condition.endswith("]"):
        condition = condition[2:-1].strip()
    if not condition:
        return False
    # Lowest precedence first: | then &.
    if "|" in condition:
        return any(evaluate_condition(p) for p in condition.split("|"))
    if "&" in condition:
        return all(evaluate_condition(p) for p in condition.split("&"))
    if condition.startswith("!") and not condition.startswith("!="):
        return not evaluate_condition(condition[1:])
    for operator in ("!=", "<=", ">=", "=", "<", ">"):
        if operator in condition:
            left, _, right = condition.partition(operator)
            return _compare(left.strip().strip('"'), operator,
                            right.strip().strip('"'))
    return condition.strip('"').lower() not in ("", "0", "false", "no")


def _compare(left: str, operator: str, right: str) -> bool:
    try:
        left_value, right_value = float(left), float(right)
    except ValueError:
        left_value, right_value = left, right
    if operator == "=":
        return left_value == right_value
    if operator == "!=":
        return left_value != right_value
    if operator == "<":
        return left_value < right_value
    if operator == ">":
        return left_value > right_value
    if operator == "<=":
        return left_value <= right_value
    return left_value >= right_value


def simulate(plan: Dialplan, context: str, dialled: str,
             variables: dict | None = None,
             max_steps: int = 100) -> SimulationResult:
    """Convenience wrapper around :class:`Simulator`."""
    return Simulator(plan, variables=variables, max_steps=max_steps).run(
        context, dialled
    )
