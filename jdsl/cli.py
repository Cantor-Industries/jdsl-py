"""The jdsl CLI: runtime (`config`, `run`, `show`) plus the harness/compiler
control surface (`capture`, `compile`, `package`, `harness`).

Harness commands import `jdsl_harness` lazily, so the dependency-light runtime core
keeps working when the harness extra is not installed."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

import typer

from jdsl import config
from jdsl.render import render
from jdsl.tree import Root

app = typer.Typer(
    add_completion=False,
    help=("Declarative behavior-tree agents. Read docs at "
          "https://cantor-industries.github.io/jdsl-py/ to understand what jdsl is."),
)
config_app = typer.Typer(help="Manage provider API keys (~/.local/share/recon/auth.json).")
app.add_typer(config_app, name="config")

package_app = typer.Typer(help="Inspect, verify, and run compiled .jdsl behavior packages.")
capture_app = typer.Typer(help="List and inspect captured trace sets.")
harness_app = typer.Typer(help="Run the local harness daemon (ingest + control plane).")
app.add_typer(package_app, name="package")
app.add_typer(capture_app, name="capture")
app.add_typer(harness_app, name="harness")


def _store_root() -> Path:
    """Where the harness keeps its store; overridable via JDSL_HARNESS_HOME."""
    return Path(os.environ.get("JDSL_HARNESS_HOME") or (Path.home() / ".local/share/jdsl-harness"))


@config_app.command("add")
def config_add(
    keys: list[str] = typer.Argument(..., help="One or more API keys to store."),
    provider: str = typer.Option("anthropic", "-p", "--provider", help="Provider name."),
) -> None:
    """Store API keys for a provider (de-duplicated, merged)."""
    try:
        merged = config.add_keys(provider, keys)
    except ValueError as err:
        typer.secho(str(err), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from None
    typer.secho(
        f"Stored {len(keys)} key(s) for {provider!r} ({len(merged)} total) at {config.auth_path()}.",
        fg=typer.colors.GREEN,
    )


@config_app.command("list")
def config_list() -> None:
    """Print the current auth config with keys masked."""
    current = config.load()
    if not current:
        typer.echo("No stored credentials.")
        return
    for provider, entry in current.items():
        typer.secho(provider, fg=typer.colors.CYAN, bold=True)
        for key in entry.get("api_keys", []):
            typer.echo(f"  {_mask(key)}")


@app.command("run")
def run(
    file: Path = typer.Argument(..., exists=True, readable=True, help="A .py file defining skills."),
    inputs: list[str] = typer.Option(
        [], "-i", "--input", help="Seed a blackboard input as key=value (repeatable)."
    ),
    atif_events: Path = typer.Option(None, "--atif-events", help="Stream the skills to a fresh .atif-e.jsonl file."),
) -> None:
    """Import ``file`` and execute every ``root()`` skill defined at module level."""
    from contextlib import ExitStack
    from uuid import uuid4

    if atif_events is not None and atif_events.exists():
        raise typer.BadParameter("output already exists", param_hint="--atif-events")
    seed = dict(_parse_kv(item) for item in inputs)
    module = _load_module(file)
    roots = [v for v in vars(module).values() if isinstance(v, Root)]
    if not roots:
        typer.secho(f"No skills (root(...)) found in {file}.", fg=typer.colors.YELLOW)
        raise typer.Exit(1)
    with ExitStack() as stack:
        if atif_events is not None:
            from jdsl.trace.redaction import Redactor
            from jdsl_harness.atif import AtifEventWriter

            try:
                writer = stack.enter_context(AtifEventWriter(atif_events, redactor=Redactor()))
            except OSError as exc:
                raise typer.BadParameter(str(exc), param_hint="--atif-events") from exc
            seed.update(trace_sink=writer, capture_id="cap_" + uuid4().hex)
        for index, skill in enumerate(roots, 1):
            typer.secho(f"▶ running {skill.name!r}", fg=typer.colors.CYAN, bold=True)
            if atif_events is not None:
                seed["episode_id"] = f"ep_{index}"
            ctx = skill.run(**seed)
            if ctx.blackboard:
                # P42: displayed state is redacted; the run itself still sees raw values.
                typer.echo(f"  blackboard: {_redacted(dict(ctx.blackboard))}")
            for w in ctx.blackboard.clobbers():
                typer.secho(f"  ⚠ {w.key!r} overwritten by {w.writer} (was set by another node)",
                            fg=typer.colors.YELLOW)


@app.command("show")
def show(file: Path = typer.Argument(..., exists=True, readable=True, help="A .py file defining skills.")) -> None:
    """Print each skill's structure as an ASCII tree (no execution, no model)."""
    module = _load_module(file)
    roots = [v for v in vars(module).values() if isinstance(v, Root)]
    if not roots:
        typer.secho(f"No skills (root(...)) found in {file}.", fg=typer.colors.YELLOW)
        raise typer.Exit(1)
    for skill in roots:
        typer.echo(render(skill))


def _parse_kv(item: str) -> tuple[str, str]:
    if "=" not in item: raise typer.BadParameter(f"--input must be key=value, got {item!r}.")
    key, value = item.split("=", 1)
    return key.strip(), value


def _load_module(file: Path):
    spec = importlib.util.spec_from_file_location(file.stem, file)
    if spec is None or spec.loader is None: raise typer.BadParameter(f"Cannot import {file}.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _mask(key: str) -> str:
    return "*" * len(key) if len(key) <= 8 else f"{key[:4]}…{key[-4:]}"


# -- package commands ---------------------------------------------------

@package_app.command("inspect")
def package_inspect(path: Path = typer.Argument(..., exists=True, help="A .jdsl or package dir."),
                    policy: Path = typer.Option(None, "-p", "--policy", exists=True,
                                                help="Operator effect policy to check against.")) -> None:
    """Show a package's manifest, capabilities, and burden metrics.

    Inspection never executes the package: no tool is bound and no effect can run.
    With `--policy`, it also reports what the host would permit for each declared
    write, which is a static reading of the policy, not a guarantee about runtime
    state.
    """
    from jdsl.package import load_package
    pkg = load_package(path)
    m = pkg.manifest
    typer.secho(f"{m.name} v{m.version}  [{m.format}]", fg=typer.colors.CYAN, bold=True)
    typer.echo(f"  task family: {m.task_family or 'n/a'}")
    typer.echo(f"  verification: {m.verification.get('status', 'unverified')} "
               f"(replay coverage {m.verification.get('replay_coverage', 'n/a')})")
    typer.echo(f"  fidelity: {m.source.get('capture_fidelity', 'n/a')}, "
               f"episodes: {m.source.get('episode_count', 'n/a')}")
    perms = pkg.permissions()
    typer.secho("  reads:  " + (", ".join(perms["reads"]) or "(none)"), fg=typer.colors.GREEN)
    typer.secho("  writes: " + (", ".join(perms["writes"]) or "(none)"),
                fg=typer.colors.RED if perms["writes"] else typer.colors.GREEN)
    # P47: a warning is not a permission. These name the places a host must
    # authorize itself because the package did not (or cannot) prove them.
    from jdsl.package.inspect import inspect_package
    warnings = inspect_package(pkg)
    if warnings:
        typer.secho("  warnings:", fg=typer.colors.YELLOW)
        for warning in warnings:
            typer.secho(f"    ! {warning}", fg=typer.colors.YELLOW)
    else:
        typer.secho("  warnings: none", fg=typer.colors.GREEN)
    if policy is not None:
        _print_policy_verdict(pkg, policy)


def _print_policy_verdict(pkg, policy_path: Path) -> None:
    """Static: which declared writes the operator policy would grant at all."""
    from jdsl_harness.policy import load_effect_policy
    effect_policy = load_effect_policy(policy_path)
    writes = pkg.permissions()["writes"]
    typer.secho(f"  policy: {effect_policy.source} (default={effect_policy.default})",
                fg=typer.colors.CYAN)
    for capability in writes:
        entry = effect_policy.tool(capability)
        if entry is None:
            verdict, colour = "DENIED (no grant)", typer.colors.RED
        else:
            terms = len(entry.preconditions)
            approval = " + approval" if effect_policy.needs_approval(capability) else ""
            verdict = f"granted ({terms} precondition(s){approval})"
            colour = typer.colors.GREEN
        typer.secho(f"    {capability}: {verdict}", fg=colour)
    if not writes:
        typer.echo("    (package declares no writes)")


@package_app.command("verify")
def package_verify(path: Path = typer.Argument(..., exists=True, help="A .jdsl or package dir.")) -> None:
    """Structurally verify a package and its digests; exit non-zero on failure."""
    from jdsl.package import PackageError, load_package
    try:
        load_package(path)  # load_package runs digest + structural verification
    except PackageError as err:
        typer.secho(f"✗ invalid package: {err}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from None
    typer.secho("✓ package is structurally valid and digests match.", fg=typer.colors.GREEN)


@package_app.command("run")
def package_run(
    path: Path = typer.Argument(..., exists=True, help="A .jdsl or package dir."),
    tools: Path = typer.Option(..., "-t", "--tools", exists=True,
                               help="A .py file exposing TOOLS (dict) and optional PREDICATES."),
    model: str = typer.Option(None, "-m", "--model", help="Model id for residual leaves."),
    inputs: list[str] = typer.Option([], "-i", "--input", help="Seed blackboard key=value."),
    policy: Path = typer.Option(None, "-p", "--policy", exists=True,
                                help="Operator effect policy (JSON). Without it, effects are denied."),
    dry_run: bool = typer.Option(False, "--dry-run",
                                 help="Read, decide, do not dispatch effects."),
    allow_effects: bool = typer.Option(
        False, "--allow-effects",
        help="Run with no effect policy. Effects are ungated; for development only."),
    approve: bool = typer.Option(False, "--approve",
                                 help="Approve effects the policy marks as needing approval."),
) -> None:
    """Bind a package to host tools and run it under an operator effect policy.

    Effects are denied unless `--policy` grants them or `--allow-effects` is given
    explicitly. A denial is reported and the run fails; it is never a warning that
    lets the call proceed. `--dry-run` reads and decides without dispatching.
    """
    from jdsl.package import load_package
    from jdsl_harness.enforcement import EffectDenied
    from jdsl_harness.policy import load_effect_policy

    pkg = load_package(path)
    mod = _load_module(tools)
    tool_map = getattr(mod, "TOOLS", None)
    if not isinstance(tool_map, dict):
        typer.secho(f"{tools} must define a TOOLS dict (logical_id -> callable).", fg=typer.colors.RED)
        raise typer.Exit(1)
    predicates = getattr(mod, "PREDICATES", {})
    seed = dict(_parse_kv(item) for item in inputs)

    if policy is not None:
        effect_policy = load_effect_policy(policy)
    elif allow_effects:
        effect_policy = None
        typer.secho("warning: --allow-effects runs with no effect policy; "
                    "nothing gates a destructive call.", fg=typer.colors.YELLOW)
    else:
        from jdsl_harness.policy import EMPTY_POLICY
        effect_policy = EMPTY_POLICY
        typer.secho("no --policy given: every effect is denied. "
                    "Pass --policy FILE, or --allow-effects for development.",
                    fg=typer.colors.YELLOW)

    effects = {c.logical_id: c.effects for c in pkg.tools}
    guarded, report = _guard(tool_map, effect_policy, effects, seed, dry_run, approve)

    try:
        root = pkg.as_root(guarded, predicates, model_id=model)
        ctx = root.run(**seed)
    except EffectDenied as error:
        typer.secho(f"denied: {error}", fg=typer.colors.RED)
        typer.echo(json.dumps(_report_payload(report), indent=2, default=str))
        raise typer.Exit(2) from error

    typer.echo(f"  blackboard: {_redacted(dict(ctx.blackboard))}")
    if report.attempted:
        typer.echo(f"  effects: {json.dumps(_report_payload(report), default=str)}")


def _guard(tool_map, effect_policy, effects, seed, dry_run, approve):
    from jdsl_harness.enforcement import GuardedRun, guard_tools

    report = GuardedRun(policy=effect_policy, dry_run=dry_run)
    guarded = guard_tools(
        tool_map, policy=effect_policy, effects=effects, state_provider=lambda: seed,
        dry_run=dry_run, approver=(lambda name, arguments: approve) if approve else None,
        report=report)
    return guarded, report


def _report_payload(report) -> dict:
    return {"dry_run": report.dry_run, "attempted": report.attempted,
            "permitted": report.permitted, "committed": report.committed,
            "blocked": report.blocked, "skipped": report.skipped,
            "approvals": report.approvals}


def _redacted(value: object) -> object:
    """Redact secrets before printing state to a terminal or a CI log (P42)."""
    from jdsl.trace.redaction import Redactor
    return Redactor().redact(value)


# -- capture commands ---------------------------------------------------

@capture_app.command("start")
def capture_start(
    host: str = typer.Option("host", help="Source host name."),
    adapter: str = typer.Option("hook", help="Capture adapter name."),
    note: str = typer.Option("", help="Optional capture note."),
) -> None:
    """Start a token-protected capture and print hook credentials."""
    from jdsl_harness.capture import CaptureCoordinator
    from jdsl_harness.store import HarnessStore
    session = CaptureCoordinator(HarnessStore(_store_root())).start_session(
        host=host, adapter=adapter, note=note)
    typer.echo(f"capture_id={session.capture_id}")
    typer.echo(f"capture_token={session.token}")
    typer.echo("Export both values to the host hook environment.")

@capture_app.command("list")
def capture_list() -> None:
    """List captures in the local harness store."""
    from jdsl_harness.store import HarnessStore
    for c in HarnessStore(_store_root()).list_captures():
        typer.echo(f"{c['capture_id']}  {c['status']:9} episodes={c['episodes']}  {c.get('note','')}")


@capture_app.command("import")
def capture_import(
    file: Path = typer.Argument(..., exists=True, readable=True,
                                help="Native episode JSONL, ATIF v2 events or trajectories, or ATIF v1 JSON."),
    capture_id: str = typer.Option(None, "-c", "--capture", help="Capture ID. ATIF defaults to a fresh ID."),
    input_format: str = typer.Option("auto", "--format", help="auto, atif, codex, claude-code or jsonl."),
) -> None:
    """Import foreign agent logs into a capture (Tier C)."""
    from jdsl_harness.adapters.import_jsonl import import_records_file
    from jdsl_harness.atif import import_atif, looks_like_atif
    from jdsl_harness.store import HarnessStore
    if input_format not in {"auto", "atif", "codex", "claude-code", "jsonl"}:
        raise typer.BadParameter("expected auto, atif, codex, claude-code or jsonl", param_hint="--format")
    store = HarnessStore(_store_root())
    if input_format == "auto":
        input_format = "atif" if looks_like_atif(file) else "jsonl"
    if input_format != "jsonl":
        try:
            cid = import_atif(store, file, capture_id=capture_id, source_format=input_format)
        except (OSError, ValueError) as exc:
            raise typer.BadParameter(str(exc)) from exc
        typer.echo(f"Imported ATIF into {cid}.")
        return
    if not capture_id:
        raise typer.BadParameter("native JSONL import requires --capture")
    events = import_records_file(file, capture_id=capture_id)
    for event in events:
        store.ingest(event)
    typer.secho(f"imported {len(events)} events into {capture_id}.", fg=typer.colors.GREEN)


@capture_app.command("export")
def capture_export(
    capture_id: str = typer.Argument(..., help="Stored capture ID."),
    output: Path = typer.Option(..., "-o", "--output", help="New .atif.jsonl or .atif-e.jsonl file."),
    document_type: str = typer.Option(None, "--format", help="events or trajectories. Defaults to the suffix."),
) -> None:
    """Export a stored capture to ATIF v2. Existing files are preserved."""
    from jdsl_harness.atif import export_atif
    from jdsl_harness.store import HarnessStore

    try:
        export_atif(HarnessStore(_store_root()), capture_id, output, document_type=document_type)
    except FileExistsError as exc:
        raise typer.BadParameter(f"output already exists: {output}") from exc
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"Exported {capture_id} to {output}.")


@capture_app.command("consolidate")
def capture_consolidate(
    file: Path = typer.Argument(..., exists=True, readable=True, help="ATIF event stream or trajectory."),
    output: Path = typer.Option(..., "-o", "--output", help="New .atif.jsonl file."),
) -> None:
    """Consolidate ATIF events or upgrade ATIF v1 JSON without importing into the store."""
    from jdsl_harness.atif import consolidate_atif

    try:
        consolidate_atif(file, output)
    except FileExistsError as exc:
        raise typer.BadParameter(f"output already exists: {output}") from exc
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"Consolidated ATIF into {output}.")


@capture_app.command("inspect")
def capture_inspect(capture_id: str = typer.Argument(..., help="Capture id.")) -> None:
    """Print the exact-lineage report for a capture."""
    from jdsl_harness.capture import CaptureCoordinator
    from jdsl_harness.store import HarnessStore
    coord = CaptureCoordinator(HarnessStore(_store_root()))
    typer.echo(json.dumps(coord.lineage_report(capture_id), indent=2, default=str))


@capture_app.command("purge")
def capture_purge(
    capture_ids: list[str] = typer.Argument(None, help="Capture ids to delete."),
    all_captures: bool = typer.Option(False, "--all", help="Purge every capture."),
    older_than_days: float = typer.Option(
        None, "--older-than-days", help="Purge captures older than this."),
    reason: str = typer.Option("explicit", help="Recorded in the tombstone."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt."),
) -> None:
    """Delete captured data, leaving a tombstone that records only the deletion.

    Purge works per capture because the event spool is append-only and hash-chained:
    removing individual events would invalidate every chain after them. Blobs are
    removed only when no surviving capture still references them.
    """
    from jdsl_harness.store import HarnessStore
    store = HarnessStore(_store_root())
    if older_than_days is not None:
        _report_purge(store.purge_expired(older_than_days=older_than_days, reason=reason))
        return
    targets = ([c["capture_id"] for c in store.list_captures()] if all_captures
               else list(capture_ids or []))
    if not targets:
        typer.secho("nothing to purge; name a capture, --all, or --older-than-days.",
                    fg=typer.colors.YELLOW)
        raise typer.Exit(code=1)
    if not yes:
        listed = ", ".join(targets[:10]) + ("..." if len(targets) > 10 else "")
        typer.confirm(f"Permanently delete {len(targets)} capture(s) ({listed})?",
                      abort=True)
    _report_purge(store.purge_captures(targets, reason=reason))


def _report_purge(reports: list[dict]) -> None:
    for report in reports:
        typer.echo(f"{report['capture_id']}  {report['status']}  "
                   f"events={report['events_indexed']}  "
                   f"blobs={report['blobs_removed']}  "
                   f"spool_bytes={report['spool_bytes']}")
    total = sum(r["events_indexed"] for r in reports)
    typer.secho(f"purged {len(reports)} capture(s), {total} indexed event(s).",
                fg=typer.colors.GREEN)


@app.command("compile")
def compile_cmd(
    capture_id: str = typer.Argument(..., help="Capture id to compile."),
    name: str = typer.Option("behavior", "-n", "--name", help="Package name."),
    out: Path = typer.Option(None, "-o", "--out", help="Write a .jdsl to this path."),
    infer_residuals: bool = typer.Option(False, "--infer-residuals",
                                         help="Emit residual predict + dynamic ref for "
                                              "varying list selections (P35; experimental)."),
    infer_guards: bool = typer.Option(False, "--infer-guards",
                                      help="Fence branch-only actions with a learned, "
                                           "evidence-gated predicate (P38; experimental)."),
) -> None:
    """Compile a capture into a verified behavior package."""
    from jdsl.package import export_jdsl, package_digest
    from jdsl_harness.compiler import compile_behavior
    from jdsl_harness.store import HarnessStore
    store = HarnessStore(_store_root())
    result = compile_behavior(store.capture_episodes(capture_id), name=name,
                              infer_residuals=infer_residuals,
                              infer_guards=infer_guards)
    typer.echo(json.dumps(result.report(), indent=2, default=str))
    if out is not None:
        path = export_jdsl(result.package, out)
        store.record_package(name, result.package.manifest.version, package_digest(result.package),
                             status="built", path=str(path))
        typer.secho(f"→ wrote {path}", fg=typer.colors.GREEN)


# -- harness daemon -----------------------------------------------------

@harness_app.command("serve")
def harness_serve(
    host: str = typer.Option("127.0.0.1", help="Bind host (loopback by default)."),
    port: int = typer.Option(8848, help="Ingest port."),
    atif_events: Path = typer.Option(None, "--atif-events", help="Mirror new events to a fresh .atif-e.jsonl file."),
    resume_atif: bool = typer.Option(False, "--resume-atif", help="Append to an intact JDSL ATIF event stream."),
) -> None:
    """Run the local ingest server (data plane). Ctrl-C to stop."""
    from contextlib import ExitStack

    from jdsl_harness.server import IngestServer
    from jdsl_harness.store import HarnessStore

    if resume_atif and atif_events is None:
        raise typer.BadParameter("requires --atif-events", param_hint="--resume-atif")
    store = HarnessStore(_store_root())
    with ExitStack() as stack:
        if atif_events is not None:
            try:
                stack.enter_context(store.stream_atif(atif_events, resume=resume_atif))
            except (ValueError, OSError) as exc:
                raise typer.BadParameter(str(exc), param_hint="--atif-events") from exc
        server = stack.enter_context(IngestServer(store, host=host, port=port))
        typer.secho(f"jdsl harness ingest listening on {server.url} (store: {_store_root()})",
                    fg=typer.colors.CYAN)
        try:
            import time
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            typer.echo("stopped.")


@app.command("tui")
def tui() -> None:
    """Open the local skill-authoring workbench."""
    try:
        from jdsl.tui import run
    except ModuleNotFoundError as error:
        if error.name == "textual":
            raise typer.BadParameter("install the TUI with `pip install jdsl[tui]`") from error
        raise
    run()


def _print_install_banner():
    green = "\033[0;32m"
    muted = "\033[0;2m"
    nc = "\033[0m"
    typer.echo(f"{green}        _        _            _            _     {nc}")
    typer.echo(f"{green}       /\\ \\     /\\ \\         / /\\         _\\ \\   {nc}")
    typer.echo(f"{green}       \\ \\ \\   /  \\ \\____   / /  \\       /\\__ \\  {nc}")
    typer.echo(f"{green}        /\\ \\_\\ / /\\ \\_____\\ / / /\\ \\__   / /_ \\_\\ {nc}")
    typer.echo(f"{green}       / /\\_// / /\\/___  // / /\\ \\___\\ / / /\\/_/ {nc}")
    typer.echo(f"{green}  _   / / /  / / /   / / / \\ \\ \\ \\/___// / /      {nc}")
    typer.echo(f"{green} /\\ \\ / / /  / / /   / / /   \\ \\ \\     / / /       {nc}")
    typer.echo(f"{green} \\ \\_\\/ / /  / / /   / / /_    \\ \\ \\   / / / ____   {nc}")
    typer.echo(f"{green}  / / /_/ / /  \\ \\__/ / //_\\__/ / /  / /_/_/ ___/\\ {nc}")
    typer.echo(f"{green} / / /__\\/ /    \\ \\___\\/ / \\ \\/___/ /  /_______/\\__/ {nc}")
    typer.echo(f"{green}\\/_______/      \\/_____/   \\_____\\/   \\_______\\/  {nc}")
    typer.echo(f"{muted}Quick start:{nc}")
    typer.echo("  jdsl run examples/greeter.py")
    typer.echo("")
    typer.echo(f"{muted}For API keys:{nc}")
    typer.echo("  echo 'ANTHROPIC_API_KEY=sk-...' >> .env")
    typer.echo("")
    typer.echo(f"{muted}Docs: {nc}https://cantor-industries.github.io/jdsl-py/")
    typer.echo("")


@app.callback()
def main():
    """Declarative behavior-tree agents.

    Read docs at https://cantor-industries.github.io/jdsl-py/.
    """
    # After any subcommand runs, show the banner once on first run or via --about
    pass


@app.command("about")
def about():
    """Show jdsl info and quickstart."""
    typer.secho("jdsl — Declarative behavior-tree agents", fg=typer.colors.CYAN, bold=True)
    _print_install_banner()


@app.command("uninstall")
def uninstall(
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt."),
) -> None:
    """Remove the curl-installed CLI while preserving captures and credentials."""
    install_root = Path.home() / ".jdsl"
    if not install_root.exists():
        typer.echo("No curl-installed jdsl CLI found.")
        return
    if not yes and not typer.confirm(f"Remove {install_root} and its PATH entry?", default=False):
        typer.echo("Cancelled.")
        return

    shutil.rmtree(install_root)
    removed = _remove_install_path_entries()
    typer.secho("Removed the curl-installed jdsl CLI.", fg=typer.colors.GREEN)
    if removed:
        typer.echo("Removed its PATH entry from: " + ", ".join(removed))
    typer.echo("Harness captures and provider credentials were preserved.")


def _remove_install_path_entries() -> list[str]:
    install_dir = Path.home() / ".jdsl" / "bin"
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    shell = Path(os.environ.get("SHELL", "sh")).name
    if shell == "fish":
        files = [Path.home() / ".config/fish/config.fish"]
    elif shell == "zsh":
        zdotdir = Path(os.environ.get("ZDOTDIR") or Path.home())
        files = [zdotdir / ".zshrc", zdotdir / ".zshenv", config_home / "zsh/.zshrc", config_home / "zsh/.zshenv"]
    elif shell == "bash":
        files = [Path.home() / ".bashrc", Path.home() / ".bash_profile", Path.home() / ".profile",
                 config_home / "bash/.bashrc", config_home / "bash/.bash_profile"]
    else:
        files = [Path.home() / ".bashrc", Path.home() / ".bash_profile", config_home / "bash/.bashrc",
                 config_home / "bash/.bash_profile"]

    removed: list[str] = []
    path_line = f"export PATH={install_dir}:$PATH"
    fish_line = f"fish_add_path {install_dir}"
    for path in dict.fromkeys(files):
        if not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        filtered: list[str] = []
        for line in lines:
            if line.strip() in (path_line, fish_line):
                if filtered and filtered[-1].strip() == "# jdsl":
                    filtered.pop()
                continue
            filtered.append(line)
        if filtered != lines:
            path.write_text("\n".join(filtered).rstrip() + "\n", encoding="utf-8")
            removed.append(str(path))
    return removed


if __name__ == "__main__":  # pragma: no cover
    app()
