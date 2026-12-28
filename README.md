# asterisk-dialplan-sim

A small, dependency-free Python tool that parses an Asterisk
`extensions.conf` dialplan and simulates dialling a number through it,
printing a step-by-step trace. It is meant for checking dialplan logic
— pattern matching, includes, `Goto`/`GotoIf` branching and variable
substitution — without running Asterisk or placing a real call.

Nothing is executed for real: `Dial`, `Playback`, `AGI` and similar
applications are recorded as trace steps only. `Set`, `Goto` and
`GotoIf` are interpreted so control flow behaves like Asterisk's.

## Requirements

Python 3.9 or newer. Standard library only; no installation is needed
to run it from a checkout.

## Usage

```console
$ python3 -m dialplan_sim examples/extensions.conf \
      --context internal --dial 2001 --var 'CALLERID(num)=1000'
Dialling 2001 in [internal] -> matched [internal] _2XXX
  1. [internal] _2XXX,1 NoOp(Calling extension 2001 from 1000)
  2. [internal] _2XXX,2 Dial(SIP/2001,20)  -- simulated dial, DIALSTATUS=ANSWER
  3. [internal] _2XXX,3 GotoIf($[ANSWER=ANSWER]?done)  -- jump to [internal] _2XXX,5
  4. [internal] _2XXX,5(done) Hangup()
Result: hungup -- Hangup reached; call ends
Variables:
    ...
```

Options:

| Option | Meaning |
| --- | --- |
| `--context NAME` | Context to dial from (default: `internal`) |
| `--dial NUMBER` | Extension/number to dial |
| `--var K=V` | Set a channel variable; repeatable, e.g. `--var 'CALLERID(num)=1000'` |
| `--max-steps N` | Stop after N steps (default: 100) |
| `--list-contexts` | List contexts, includes and extensions, then exit |
| `--no-warnings` | Suppress dialplan warnings |
| `--no-vars` | Do not print final variables |

Exit codes: `0` the call completed or hung up cleanly, `1` parse
error / unknown context / no matching extension, `2` loop, max-steps
reached, or an unresolvable `Goto`/`GotoIf`.

## What is supported

**Parsing**

- `[context]` sections, `exten => pattern,priority,App(args)` and
  `same => n,App(args)`, including priority labels
  (`same => n(label),...`)
- `include => other-context` (transitive, cycle-safe)
- `[globals]` variables, template sections (`[name](!)`) and
  inheritance (`[name](template)`)
- `;` comments (including trailing comments and `\;` escapes)
- `hint` priorities are recognised and reported, not simulated

**Pattern matching** (a leading `_` marks a pattern)

| Token | Matches |
| --- | --- |
| `X` | any digit 0–9 |
| `Z` | any digit 1–9 |
| `N` | any digit 2–9 |
| `[123]`, `[1-5]`, `[1-35]` | a character from the set/range |
| `.` | one or more characters |
| `!` | zero or more characters |
| anything else | that literal character |

Precedence follows Asterisk's "most specific pattern wins" rule: an
exact extension beats any pattern; then, token by token, a literal
beats a character class (smaller class beats larger), which beats
`N`, then `Z`, then `X`, then `.`, then `!`. A fixed-length pattern
beats one ending in a wildcard (`_X` beats `_X!` for a one-digit
number). Extensions from the dialled context are considered before
included contexts when specificity ties.

**Simulation**

- Variable substitution: `${EXTEN}`, `${CONTEXT}`, `${PRIORITY}`,
  `${CALLERID(num)}`, any `--var` or `Set()` variable, and substring
  syntax `${EXTEN:1}` / `${EXTEN:0:3}`. Unknown variables expand to
  empty, as in Asterisk.
- `Set(VAR=value)` (including `Set(CALLERID(name)=...)` and
  `GLOBAL(...)`/`LOCAL(...)` wrappers)
- `Goto(label)`, `Goto(priority)`, `Goto(exten,priority)`,
  `Goto(context,exten,label)`, and the equivalent `GotoIf` forms
- `GotoIf(condition?true-dest[:false-dest])` with `$[...]` wrapping,
  `=`, `!=`, `<`, `>`, `<=`, `>=`, `&`, `|`, leading `!`, and plain
  truthiness (`0`/empty/`false` are false)
- `Dial` sets `DIALSTATUS=ANSWER` unless you preset it with
  `--var DIALSTATUS=NOANSWER` (useful for testing the no-answer path)
- `Answer`, `Hangup`, `Playback`, `Wait`, `NoOp`, `AGI`, `Echo`,
  `VoiceMailMain`, `Queue`, … are traced; unknown applications are
  traced and flagged in the trace note

**Warnings** (printed to stderr, suppress with `--no-warnings`)

- duplicate priorities or labels (the first definition wins)
- steps after `Hangup` with no label (probably unreachable)
- extensions that do not start at priority 1, and priority gaps
- `include` of an unknown context, and circular includes

**Loop protection**

Revisiting the same step with unchanged variables is reported as a
loop immediately; otherwise simulation stops after `--max-steps`
steps (default 100).

## Limitations

This is a logic checker, not a full Asterisk emulation:

- No real channels, media, timing or DTMF; `Read`/`Background` do not
  collect digits, so IVR branches that depend on caller input must be
  driven with `--var`.
- Functions other than variable-style lookups (e.g. `${LEN(...)}`,
  `${IF(...)}`) are not evaluated and expand to empty.
- Expressions are limited to the comparisons listed above; arithmetic
  inside `$[...]` is not evaluated.
- `Gosub`/`Return`, `ExecIf`, `GotoIfTime` and macros are traced, not
  interpreted.
- AEL (`extensions.ael`) and `extensions.lua` are not supported.

## Library use

```python
from dialplan_sim import parse_file, simulate

plan = parse_file("examples/extensions.conf")
for warning in plan.warnings:
    print("warning:", warning)

result = simulate(plan, "internal", "2001",
                  variables={"CALLERID(num)": "1000"})
print(result.status)            # "hungup"
for step in result.trace:
    print(step.render())
```

## Tests

```console
$ python3 -m unittest discover -s tests -v
```

## Example dialplan

See [`examples/extensions.conf`](examples/extensions.conf) — a generic
dialplan with fictional internal extensions (a fixed extension, a
`_2XXX` phone range, a `9.` outbound pattern, and an included
services context). Try:

```console
$ python3 -m dialplan_sim examples/extensions.conf --dial 1000
$ python3 -m dialplan_sim examples/extensions.conf --dial 6000
$ python3 -m dialplan_sim examples/extensions.conf --dial 9123
$ python3 -m dialplan_sim examples/extensions.conf --list-contexts
```

## License

MIT — see [LICENSE](LICENSE).
