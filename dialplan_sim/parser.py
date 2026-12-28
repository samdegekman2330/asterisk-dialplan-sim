"""Parser for Asterisk ``extensions.conf`` files.

Supported lines::

    [context]
    exten => pattern,priority,Application(arguments)
    exten => pattern,priority(label),Application(arguments)
    same  => n,Application(arguments)
    same  => n(label),Application(arguments)
    include => other-context
    ; comment

A ``[globals]`` section with ``NAME=value`` lines is also understood;
those values seed the simulator's variables. Template sections
(``[name](!)``) and section inheritance (``[name](template)``) are
accepted syntactically; template contents are merged into inheriting
contexts.

Anything else produces a warning rather than a hard failure, except
structurally broken ``exten``/``same`` lines, which raise
:class:`DialplanError` with the offending line number.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .pattern import Pattern, PatternError


class DialplanError(ValueError):
    """Raised for a structurally invalid dialplan line."""


@dataclass
class Step:
    context: str
    extension: str  # raw extension / pattern text, e.g. "_2XXX"
    priority: int
    label: str | None
    app: str
    args: str
    line_no: int


@dataclass
class Extension:
    context: str
    pattern: Pattern
    steps: dict = field(default_factory=dict)  # priority -> Step
    labels: dict = field(default_factory=dict)  # label -> priority

    @property
    def raw(self) -> str:
        return self.pattern.raw

    def sorted_steps(self) -> list:
        return [self.steps[p] for p in sorted(self.steps)]


@dataclass
class Context:
    name: str
    extensions: list = field(default_factory=list)  # list[Extension]
    includes: list = field(default_factory=list)  # list[str]
    line_no: int = 0
    is_template: bool = False

    def find_extension(self, raw: str):
        for ext in self.extensions:
            if ext.raw == raw:
                return ext
        return None


@dataclass
class Dialplan:
    contexts: dict = field(default_factory=dict)  # name -> Context
    globals: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)

    def context_names(self) -> list:
        return [n for n, c in self.contexts.items() if not c.is_template]


_SECTION_RE = re.compile(r"^\[\s*([^\]]+?)\s*\]\s*(?:\(([^)]*)\))?\s*$")
_PRIORITY_RE = re.compile(r"^(\d+|n|s)(?:\(([^)]+)\))?$", re.IGNORECASE)
_APP_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)\s*(?:\((.*)\))?$", re.DOTALL)


def _strip_comment(line: str) -> str:
    """Remove a ``;`` comment, honouring ``\\;`` escapes and quotes."""
    out = []
    in_quote = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line) and line[i + 1] == ";":
            out.append(";")
            i += 2
            continue
        if ch == '"':
            in_quote = not in_quote
        if ch == ";" and not in_quote:
            break
        out.append(ch)
        i += 1
    return "".join(out).strip()


def split_top_level(text: str, separator: str = ",") -> list:
    """Split *text* on *separator* outside (), [], {} and quotes."""
    parts, depth, in_quote, current = [], 0, False, []
    for ch in text:
        if ch == '"':
            in_quote = not in_quote
        elif not in_quote and ch in "([{":
            depth += 1
        elif not in_quote and ch in ")]}":
            depth = max(0, depth - 1)
        if ch == separator and depth == 0 and not in_quote:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
    parts.append("".join(current))
    return parts


def parse(text: str, source: str = "<string>") -> Dialplan:
    """Parse dialplan *text* into a :class:`Dialplan`."""
    plan = Dialplan()
    current: Context | None = None
    in_globals = False
    last_ext: Extension | None = None
    last_priority: int | None = None
    pending_inheritance: list = []  # (context name, [template names], line)

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = _strip_comment(raw_line)
        if not line:
            continue

        section = _SECTION_RE.match(line)
        if section:
            name = section.group(1).strip()
            options = (section.group(2) or "").strip()
            in_globals = name.lower() == "globals"
            last_ext = last_priority = None
            if in_globals:
                current = None
                continue
            is_template = options == "!"
            current = plan.contexts.get(name)
            if current is None:
                current = Context(name=name, line_no=line_no,
                                    is_template=is_template)
                plan.contexts[name] = current
            elif is_template:
                current.is_template = True
            if options and not is_template:
                templates = [t.strip() for t in options.split(",") if t.strip()]
                pending_inheritance.append((name, templates, line_no))
            continue

        if in_globals:
            if "=" in line:
                key, _, value = line.partition("=")
                plan.globals[key.strip()] = value.strip()
            else:
                plan.warnings.append(
                    f"{source}:{line_no}: ignoring line in [globals]: {line!r}"
                )
            continue

        if current is None:
            plan.warnings.append(
                f"{source}:{line_no}: line outside any context ignored: {line!r}"
            )
            continue

        if "=>" in line:
            keyword, _, rest = line.partition("=>")
        elif "=" in line and line.split("=", 1)[0].strip().lower() in (
            "exten", "same", "include",
        ):
            keyword, _, rest = line.partition("=")
        else:
            plan.warnings.append(
                f"{source}:{line_no}: unrecognised line ignored: {line!r}"
            )
            continue
        keyword = keyword.strip().lower()
        rest = rest.strip()

        if keyword == "include":
            target = split_top_level(rest)[0].strip()
            if not target:
                raise DialplanError(f"{source}:{line_no}: empty include")
            if target not in current.includes:
                current.includes.append(target)
            continue

        if keyword not in ("exten", "same"):
            plan.warnings.append(
                f"{source}:{line_no}: unsupported directive {keyword!r} ignored"
            )
            continue

        fields = split_top_level(rest)
        if keyword == "exten":
            if len(fields) < 3:
                raise DialplanError(
                    f"{source}:{line_no}: expected "
                    f"'exten => pattern,priority,App(args)', got: {line!r}"
                )
            ext_raw = fields[0].strip()
            priority_text = fields[1].strip()
            app_text = ",".join(fields[2:]).strip()
            try:
                pattern = Pattern.parse(ext_raw)
            except PatternError as exc:
                raise DialplanError(f"{source}:{line_no}: {exc}") from exc
            extension = current.find_extension(ext_raw)
            if extension is None:
                extension = Extension(context=current.name, pattern=pattern)
                current.extensions.append(extension)
            # 'n' after an exten line continues that same extension if it
            # already has steps; otherwise it is an error caught below.
            previous = max(extension.steps) if extension.steps else None
        else:  # same
            if last_ext is None or last_ext.context != current.name:
                raise DialplanError(
                    f"{source}:{line_no}: 'same =>' without a preceding "
                    f"'exten =>' in context [{current.name}]"
                )
            if len(fields) < 2:
                raise DialplanError(
                    f"{source}:{line_no}: expected 'same => priority,App(args)', "
                    f"got: {line!r}"
                )
            extension = last_ext
            ext_raw = extension.raw
            priority_text = fields[0].strip()
            app_text = ",".join(fields[1:]).strip()
            previous = last_priority

        if priority_text.lower() == "hint":
            plan.warnings.append(
                f"{source}:{line_no}: hint for {ext_raw!r} recorded as a "
                f"warning only (hints are not simulated)"
            )
            last_ext, last_priority = extension, previous
            continue

        match = _PRIORITY_RE.match(priority_text)
        if not match:
            raise DialplanError(
                f"{source}:{line_no}: invalid priority {priority_text!r}"
            )
        prio_token, label = match.group(1).lower(), match.group(2)
        if prio_token == "n":
            if previous is None:
                raise DialplanError(
                    f"{source}:{line_no}: priority 'n' with no previous "
                    f"priority for extension {ext_raw!r}"
                )
            priority = previous + 1
        elif prio_token == "s":
            priority = 1
        else:
            priority = int(prio_token)

        app_match = _APP_RE.match(app_text)
        if not app_match:
            raise DialplanError(
                f"{source}:{line_no}: cannot parse application {app_text!r}"
            )
        app = app_match.group(1)
        args = app_match.group(2) or ""

        step = Step(context=current.name, extension=ext_raw,
                    priority=priority, label=label, app=app, args=args,
                    line_no=line_no)
        if priority in extension.steps:
            first = extension.steps[priority]
            plan.warnings.append(
                f"{source}:{line_no}: duplicate priority {priority} for "
                f"[{current.name}] {ext_raw} (first defined on line "
                f"{first.line_no}); keeping the first definition"
            )
        else:
            extension.steps[priority] = step
            if label:
                if label in extension.labels:
                    plan.warnings.append(
                        f"{source}:{line_no}: duplicate label {label!r} for "
                        f"[{current.name}] {ext_raw}; keeping the first"
                    )
                else:
                    extension.labels[label] = priority
        last_ext, last_priority = extension, priority

    _apply_inheritance(plan, pending_inheritance, source)
    _collect_warnings(plan, source)
    return plan


def _apply_inheritance(plan: Dialplan, pending: list, source: str) -> None:
    for name, templates, line_no in pending:
        target = plan.contexts[name]
        for template_name in templates:
            template = plan.contexts.get(template_name)
            if template is None:
                plan.warnings.append(
                    f"{source}:{line_no}: context [{name}] inherits from "
                    f"unknown template [{template_name}]"
                )
                continue
            for include in template.includes:
                if include not in target.includes:
                    target.includes.append(include)
            for ext in template.extensions:
                existing = target.find_extension(ext.raw)
                if existing is None:
                    copied = Extension(context=name, pattern=ext.pattern)
                    copied.steps = dict(ext.steps)
                    copied.labels = dict(ext.labels)
                    target.extensions.append(copied)
                else:
                    for prio, step in ext.steps.items():
                        existing.steps.setdefault(prio, step)
                    for label, prio in ext.labels.items():
                        existing.labels.setdefault(label, prio)


def _collect_warnings(plan: Dialplan, source: str) -> None:
    for context in plan.contexts.values():
        if context.is_template:
            continue
        for include in context.includes:
            if include not in plan.contexts:
                plan.warnings.append(
                    f"{source}: [{context.name}] includes unknown context "
                    f"[{include}]"
                )
        for ext in context.extensions:
            if not ext.steps:
                plan.warnings.append(
                    f"{source}: [{context.name}] {ext.raw} has no priorities"
                )
                continue
            priorities = sorted(ext.steps)
            if priorities[0] != 1:
                plan.warnings.append(
                    f"{source}: [{context.name}] {ext.raw} starts at priority "
                    f"{priorities[0]}, not 1; it cannot be entered by dialling "
                    f"(only via Goto to that priority)"
                )
            for earlier, later in zip(priorities, priorities[1:]):
                if later > earlier + 1:
                    plan.warnings.append(
                        f"{source}: [{context.name}] {ext.raw} has a priority "
                        f"gap ({earlier} -> {later}); execution stops at the gap "
                        f"unless a Goto jumps over it"
                    )
            seen_hangup = False
            for step in ext.sorted_steps():
                if seen_hangup and not step.label:
                    plan.warnings.append(
                        f"{source}:{step.line_no}: [{context.name}] {ext.raw},"
                        f"{step.priority} {step.app}() looks unreachable: it "
                        f"follows Hangup and has no label for a Goto to land on"
                    )
                if step.app.lower() == "hangup":
                    seen_hangup = True
    # Circular includes.
    for name in plan.context_names():
        stack, visited = [(name, [name])], set()
        while stack:
            node, path = stack.pop()
            ctx = plan.contexts.get(node)
            if ctx is None:
                continue
            for include in ctx.includes:
                if include in path:
                    plan.warnings.append(
                        f"{source}: circular include: "
                        f"{' -> '.join(path + [include])}"
                    )
                elif include not in visited:
                    visited.add(include)
                    stack.append((include, path + [include]))


def parse_file(path: str) -> Dialplan:
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return parse(handle.read(), source=path)
