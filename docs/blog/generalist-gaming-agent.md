# JDSL for the Generalist Gaming Agent

*A technical note on real-time control, bounded planning, and compiling play into policy.*

The **Generalist Gaming Agent** benchmark asks for one offline agent that plays
**32 browser games across 10 genres** from raw pixels and a short brief, with
**28 of the games never distributed**. The agent sees only `obs.image` (the current
frame), `obs.history` (up to 8 earlier frames), and `obs.info` (the objective and
controls). The important constraint is not the vision — it is the clock:

> The game does not wait for your agent. It runs at **20 frames per second** with a
> **decision point every 4 frames (200 ms)**. A reply takes effect at the first
> decision point after it arrives.

This note is about where JDSL — a behavior-tree runtime with a capture → compile
pipeline — fits into that problem, and what we built to test the fit. It is not a
claim that JDSL plays the games. It does not do perception and it does not train a
policy. It is a claim about the two layers that are genuinely hard to build and
genuinely worth separating: the **control plane** and the **distillation** of slow
deliberation into fast, offline policy.

Two runnable artifacts back this post:

- `examples/game_agent.py` — the always-on two-speed outer loop.
- `examples/harness/game_capture.py` — capture → compile → run, turning one game's
  deliberate play into a small `.jdsl` package.

---

## 1. The benchmark in one screen

| Dimension | Value |
| --- | --- |
| Games | 32 games, 10 genres, 10 minutes of game time each |
| Shipped samples | 4 (`off_line` is the local one); 28 hidden until evaluation |
| Observation | JPEG frame (`obs.image`), recent frames (`obs.frames`), up to 8 earlier (`obs.history`), brief + clock (`obs.info`), last reply result (`obs.last_action`) |
| Actions | 11 tools: `click`, `move`, `drag`, `scroll`, `press_key`, `hold_keys`, `key_down`, `key_up`, `wait`, `sequence`, `skip` |
| Cadence | 20 FPS, decision every 200 ms; reply lands at the first point after it arrives |
| Coalescing | Every reply except `skip` replaces the remaining running inputs; `skip` lets them play on |
| Scoring | Per-game progress mapped to `[0, 1]` between a do-nothing floor and a human baseline |
| Leaderboard | Mean over 16 public games (incl. 4 samples); private mean over the other 16 |
| Submission | One notebook, `agent.py` with an `Agent.step(obs, tools) -> Action`, served with `GGAInferenceServer`; CPU or GPU ≤ 9 h, **no internet** |

The observation is *the action coordinate system*: `obs.image` bytes index
directly into the `(x, y)` a mouse action expects. That is a quiet gift — the
agent never has to learn a screen-to-input transform, only *what* to click.

---

## 2. Why this is hard for current agents

Three forces collide.

1. **The clock runs while the model thinks.** A frontier model's round trip is
   hundreds of milliseconds to seconds. At 200 ms decision points, a reply can be
   several decision points stale. This is the failure the competition names: agents
   "act too late."
2. **Partial information.** The agent sees a screen, not state. It must infer
   dynamics, goals, and affordances from pixels and a two-line brief.
3. **A shared notebook, no per-game tuning.** One `Agent` instance plays all 32
   games back to back; `obs.elapsed_s` dropping near 0 signals a new game. You get
   one shot per game and cannot hand-port each.

The naive design — send the frame to an LLM, get an action, send the next frame —
loses on force (1) immediately. The design that survives is a **two-speed loop**.

![Two-speed loop on one clock](figures/two-speed-loop.svg)

A fast, model-free lane that runs every frame, and a slow, bounded deliberative
lane that updates the plan less often. The slow lane may call a model, but it is
never allowed to hold the clock. Two properties make it work:

- the fast lane can always act, even if the slow lane is still thinking;
- a plan the slow lane does return is *durable* — it steers the next several
  decision points through shared memory.

JDSL's contribution is that both properties are **structural** in a behavior tree,
not conventions you hope the model respects.

---

## 3. Where JDSL sits

It is worth being precise, because it determines what you still have to build.

![Where JDSL sits in the stack](figures/jdsl-in-the-stack.svg)

| Layer | Who builds it |
| --- | --- |
| Control plane / real-time scheduling | **JDSL** (`seq`/`sel`/`repeat`/`timeout`/`guard`) |
| Shared working memory across the two speeds | **JDSL** (the blackboard) |
| Distilling slow play into fast policy | **JDSL** harness (`capture → compile → .jdsl`) |
| Perception: frame → features/objects | **You** (a `@tool`) |
| Reactive policy: features → input | **You** (a `@tool`, table, or small net) |
| Learning / RL | **You** |

JDSL is the outer loop and the compiler. Everything that touches pixels is a host
tool you supply. That split is deliberate: the presentation-mostly control logic
stays auditable and deterministic, and only genuine judgment reaches a model.

---

## 4. The two-speed loop, in JDSL

`examples/game_agent.py` wires the loop over a tiny deterministic stand-in game
(no network, no key) so the structure is legible without a GPU. Strip the labels
and it is this:

```python
seq(
    oneshot(store(act(observe), "brief")),                      # glance at controls once
    repeat(
        seq(
            store(act(observe), "observation"),                 # perceive the current screen
            store(act(assess, ref("observation")), "status"),   # fast, model-free state
            timeout(store(act(plan, ref("observation")), "plan"), seconds=0.5),  # SLOW, bounded
            sel(                                                # FAST branch, no model call
                seq(guard({"eq": [{"ref": "status.stuck"}, "yes"]}),
                    store(act(explore, ref("observation")), "action")),   # recovery
                store(act(act_on, ref("plan")), "action"),                 # execute the plan
            ),
            store(act(advance), "tick"),                        # clock + terminal check
        ),
        until=guard({"eq": [{"ref": "tick.episode_over"}, "yes"]}),
        max=20,
    ),
)
```

Each combinator is doing a specific job against the benchmark's constraints:

- **`oneshot(...)`** — the "glance at the controls" step. It runs exactly once per
  episode. In a real agent this is where the brief is parsed into a genre,
  control map, and objective, and cached on the blackboard. Across 32 games you
  reset it on the `elapsed_s → 0` boundary.
- **`repeat(..., until=…, max=…)`** — the tick loop. `until` is the terminal
  guard (`episode_over`); `max` guarantees the loop is bounded even if the game
  never ends. A compiled package's repeat is validated to a hard cap
  (`_MAX_REPEAT = 1000`), so an unbounded loop can never ship.
- **`timeout(..., seconds=…)`** — *the* primitive for "the game doesn't pause while
  you think." The slow leaf runs in a worker and fails to the surrounding tree if
  it overruns, so a stalled model degrades to the fast path instead of freezing
  the episode. Replace the deterministic `plan` with
  `predict("observation -> plan")` and the timeout is what keeps it honest.
- **`guard(expression)`** — a model-free predicate over the blackboard. Recovery
  ("am I stuck repeating myself?") is decided deterministically, at frame speed,
  with no model call. This is the direct answer to the benchmark's "get stuck
  repeating the same move" failure mode.
- **`sel(...)`** — try recovery first; if its guard fails, execute the plan. The
  branch is chosen by guard truth, not by a model.
- **the blackboard** — `observation`, `status`, `plan`, `tick`. This is the shared
  memory that lets a slow plan steer many fast decisions. Values flow as
  `ref("plan")`; every write is provenance-tracked, so you can see exactly which
  node produced what.

Run it:

```bash
uv run jdsl show examples/game_agent.py     # the structure, no execution
uv run jdsl run  examples/game_agent.py     # one episode; prints the blackboard
```

The fast `assess`/`explore`/`act_on` tools are where your perception and reactive
policy live. The loop around them does not change when you swap a table for a
network.

---

## 5. The perception gap, and how to bridge it

JDSL's model leaves are text: `Predict` and `React` send text and parse text.
Raw frames never enter the tree. That is the honest boundary. You bridge it with a
`@tool` that reduces a frame to structured, model-readable state:

```python
@tool
def observe(obs) -> dict:
    """Reduce one frame to the fields the tree branches on."""
    return {
        "hud": {"score": read_score(obs.image), "level": read_level(obs.image)},
        "player": locate(obs.image, "player"),
        "objects": [{"id": i, "kind": k, "x": x, "y": y, "box": box}
                    for i, (k, x, y, box) in enumerate(detect(obs.image))],
        "displacement": motion(obs.history[-1], obs.image),   # how the screen moved
    }
```

Now the model sees discrete fields, not a JPEG, and — crucially — the exact
coordinate it needs is *already in the observation*, so projecting a choice back to
a click is deterministic. This is also what makes the skill compilable: structured
fields produce exact dataflow, which is what the compiler mines (section 6).

Because the observation's pixels are the action coordinates, the reactive layer can
often be simple: track a detected object, compute the offset from the viewport
center or the agent sprite, and emit a `move`/`click`. Put that in `act_on` as a
model-free tool and the slow lane only has to choose *which* object and *what*
tactic — the part that is actually judgment.

---

## 6. Distilling play into fast, offline policy

This is the part competitors are least likely to build, and the part most aligned
with the scoring and runtime constraints.

The setup: a "teacher" player (a careful policy, a frontier model, or a replay you
value) plays a game, and its decisions are captured as canonical traces. The
compiler then mines the *reusable* structure — sequencing, exact dataflow, guards,
recovery — and leaves only irreducible judgment as a small typed signature. What
ships is a `.jdsl` package that runs with a tiny model or none.

![Capture, compile, run](figures/capture-compile-run.svg)

`examples/harness/game_capture.py` demonstrates the full spine on a stand-in game
whose only genuine judgment is *which visible target to take*:

```python
seq(
    store(act(sense), "observation"),                 # perception
    predict("observation -> target_index"),           # the judgment
    store(act(collect, target_id=chosen_id), "collected"),  # the copy
)
```

Here `chosen_id` is the exact value the teacher copied out of the screen. The
compiler's lineage stage notices the argument equals an element of the observed
list, and rewrites the copy into a **ref**:

```json
{"target_id": {"ref": "observation.targets[$target_index].id"}}
```

The `$target_index` is symbolic: the runtime resolves it with the index the model
chose. The model is asked only for the index; deterministic code copies the id.
Measured on this prototype:

| Metric | Value |
| --- | --- |
| Verification | passed |
| Replay coverage | **1.0** |
| Model burden (residual decisions) | **0.33** (one `predict`) |
| Deterministic coverage | **0.67** |
| Exact dataflow refs | **1** |

And the compiled package, run with a *different* small model on an **unseen** game,
picks the right target:

```bash
$ uv run python examples/harness/game_capture.py
verification : passed (replay coverage 1.0 )
capabilities : ['collect', 'sense']
model burden : 0.3333 (residual decisions 1 )
deterministic: 0.6667
dataflow refs: 1
played       : {'collected': 'G7-1', 'value': 3}
```

This is the whole thesis in miniature: a slow, careful play becomes a fixed
`sense` → small `predict` → fixed `collect`, with the model copying nothing and
choosing only the index. Scale that to a game's actual decisions — aim target,
steering direction, item priority, ability selection — and the residual burden is
what stays in the small model at evaluation time.

The pipeline is the harness spine, and each stage is deterministic:

```
capture → normalize → consolidate → staticize → verify → package
```

- **normalize** turns raw events into steps, annotating each argument with its
  exact source path and symbolic index.
- **consolidate** groups facts across episodes, counting support and
  counterexamples into conservative evidence grades. A claim contradicted where it
  applies is *contested* and never becomes a hard rule.
- **staticize** builds Behavior IR from the modal successful trajectory:
  constants, then verified refs, then fixed actions, and only the leftover
  judgment as a model leaf.
- **verify** replays the compiled refs and guards against the captured states; the
  loader re-checks structure and digests before binding host tools.

Packages are portable and code-free: restricted IR, typed signatures, safe guard
expressions, references to named host capabilities. No arbitrary Python ships.

---

## 7. The temporal budget is the real design constraint

![Reply latency versus the decision clock](figures/temporal-budget.svg)

It helps to hold the arithmetic in your head. A decision model replying in ~80 ms
lands at the next 200 ms point and keeps perfect cadence. A planner replying in
~900 ms lands four points later — but it is **not dropped**, and because the fast
lane kept acting, the episode never stalled. The plan simply becomes the input to
the next decision instead of this one.

Three consequences for a JDSL agent:

1. **Wrap every model leaf in `timeout(...)`.** A late reply should fail to a
   deterministic fallback, not freeze the loop.
2. **Reply at decision cadence; plan less often.** The fast lane answers every
   point; the slow lane updates the plan every few hundred milliseconds.
3. **Make the fast lane always able to act.** If it can move, aim, or `skip` on its
   own, a slow or refused plan costs you a little, not the game. `skip` is a
   first-class action for exactly this: reply `skip` to let the running inputs play
   on while you think.

A subtlety worth designing for: a refused or late reply is not wasted. Its reason
arrives in `obs.last_action`, which is a perfect `guard` input for the next tick —
"last action refused → try the recovery branch."

---

## 8. Findings

What the prototype actually taught us.

- **The control plane belongs in a tree, and the tree stays put.** The loop shape —
  `oneshot` brief, `repeat` tick, `timeout` plan, `sel` recover — did not change
  when we swapped the deterministic planner for an LLM leaf. The thing you iterate
  on is the leaves, not the control flow. That is the whole point of separating
  procedure from judgment.
- **Model-free recovery is cheap and high-value.** Stuck-detection as a `guard`
  costs nothing and runs at frame speed. The benchmark calls this failure out
  explicitly; a selector plus a guard addresses it without a model.
- **Structured observations make behavior compilable.** When the frame is reduced
  to discrete fields, the compiler can prove exact dataflow and delete the
  copying. When the only signal is raw pixels, there is nothing to mine — so the
  shape of your perception tool directly determines how much of the behavior can
  be distilled.
- **The compiler is conservative by design, and that is a feature here.** It only
  promotes claims with support and no counterexamples where applicable. On a
  28-hidden-game benchmark, a policy that over-claims is worse than one that
  defers to a small model.
- **Verification is replay fidelity, not correctness.** Passing replay means the
  deterministic parts reproduce the traces they came from. Held-out evaluation is
  separate — hence `held_out_fraction` exists in the compiler.

What the prototype did **not** show, and we will not pretend otherwise: it never
saw a real frame, never called a real model, and never trained a policy. It proves
the architecture and the compilation path, on a stand-in game, end to end.

---

## 9. A concrete plan for one submission

A realistic mapping of these pieces onto the competition:

1. **One shared tree, per-genre branches.** A single `Agent` whose tree is the
   five-stage loop, with `sel` branches gated by `check("genre", …)` /
   `guard(...)` filled in from the brief. One instance, all 32 games, reset on the
   `elapsed_s → 0` boundary.
2. **A perception `@tool`** that turns `obs.image` into HUD state, tracked objects,
   and screen displacement. Bring a lightweight detector/embedder; it is the one
   genuinely CV-shaped piece.
3. **A reactive `@tool`** for the fast lane: aim at a detected object, move toward
   it, emit keys. Model-free; runs at decision cadence.
4. **A bounded planner leaf**: `timeout(predict("observation -> tactic"), seconds=…)`
   or a `react` leaf for rare strategy calls. Never in the frame path.
5. **An exploration tactic** for unknown games: a `sel` over "known affordance →
   use it" and "unknown → probe safely", gated by `guard` on the observation.
6. **The harness in the loop.** During practice on the four samples, capture plays,
   `compile` the reusable parts, and verify. Ship the deterministic skeleton with
   your tuned leaves; keep only real judgment in the model.

The two starter notebooks map cleanly onto this: the **decision-model** starter is
the fast lane; the **LLM** starter is the slow lane. JDSL is the structure that
keeps them from fighting over the clock.

---

## 10. Honest limits

- **No vision.** Model leaves are text; a frame must be reduced to fields by a host
  tool. This is the single biggest gap and it is on you.
- **Synchronous interpreter.** The runtime is a synchronous tree walk. The fast
  lane should live outside it (its own thread or service) with JDSL as the slow
  brain. `timeout` bounds the slow lane; it does not make JDSL real-time.
- **`timeout` abandons, it does not kill.** On overrun the worker is dropped (Python
  cannot kill a thread), so keep timed leaves side-effect-free — read-only
  perception and model calls, not input emission.
- **No learning.** The compiler mines observed behavior; it does not train. The
  frame→input policy is still yours to learn.
- **Verification is fidelity, not proof.** Replay shows the compiled parts
  reproduce their source traces; held-out games are the real test.

---

## 11. Reproduce it

```bash
# the outer loop (deterministic, no key)
uv run jdsl show examples/game_agent.py
uv run jdsl run  examples/game_agent.py

# capture -> compile -> run onto an unseen game
uv run python examples/harness/game_capture.py

# inspect the compiled policy (the script prints its temp path, or re-export one)
uv run python examples/harness/game_capture.py

# the tests for both
uv run pytest test/test_game_agent_example.py -q
```

Files:

```text
examples/game_agent.py                 the two-speed outer loop
examples/harness/game_capture.py       capture -> compile -> run
test/test_game_agent_example.py        structure, recovery, bounded episode, distillation
docs/blog/figures/                     the diagrams in this post
```

The takeaway, if you remember one line: **let the tree own the clock and the
procedure, let the model own only the judgment, and compile the procedure so the
model does less of it under time pressure.**
