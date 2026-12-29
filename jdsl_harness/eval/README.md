# Evaluation

Use the [evaluation guide](../../docs/evaluation.md) for execution, metrics and
safety boundaries. The public examples run against in-memory tools and fixtures.

| Task | Start here |
| --- | --- |
| Define tool behavior and fresh state | [World registry](world.py), [fixtures](fixtures.py) |
| Define a multi-step task | [Workflows](workflows/), [contracts](workflows/contracts.py), [training](workflows/training.py) |
| Check a recovered procedure | [Admission](admission.py), [execution](execution.py) |
| Verify effects against the task contract | [Checker](checker.py), [workflow obligations](workflows/obligations.py) |
| Compare methods on the same inputs | [Comparison](comparison.py), [splits](split.py), [checkpoints](checkpoint.py) |
| Account for inference, time and costs | [Instrumentation](instrumentation.py), [metrics](metrics.py), [reporting](reporting.py) |

Run the offline checks from the repository root.

```sh
uv run pytest test/test_eval_execution.py test/test_eval_workflow_smoke.py
```

Keep run outputs, credentials, provider transcripts and private task data outside
the package. Use temporary directories for tests. Tests in the public tree
must run from a clean checkout without access to local experiments.
