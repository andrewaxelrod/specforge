"""Async CLI — the durable approve / reject / edit loop (build spec §7).

Design notes:
  * The graph is async (`deep_research`), so we drive it with `astream`/`aget_state`
    and a durable `AsyncSqliteSaver` checkpointer (§2, §3).
  * `thread_id` is CONSTANT across loop iterations so the runtime always loads the
    right checkpoint; the first iteration passes a plain dict, every later one a
    `Command(resume=...)` (§7).
  * Interrupts surface as a `__interrupt__` entry in the updates stream (and via
    `snapshot.next`), NOT as an exception — so any exception escaping the run is a
    genuine failure. The `deep_research` fail-loud path (I7) is caught here at the
    run boundary: we print `research failed — run aborted` and exit non-zero,
    keeping it distinct from the HITL interrupt path.

    (The spec sketches `astream_events(version="v3")`; that stream-object surface
    is an OPEN/unverified item (§7/§13). We use the stable `astream` + `__interrupt__`
    contract instead — same async, same `durability="sync"`, same behaviour.)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.errors import GraphInterrupt
from langgraph.types import Command

from . import config
from .graph import build_graph
from .observability import bootstrap, run_config


def _render_interrupt(value: dict) -> None:
    print("\n" + "=" * 72)
    print("HUMAN APPROVAL REQUIRED")
    print("=" * 72)
    signal = value.get("grounding_signal", "standards_matched")
    if signal != "standards_matched":
        print(f"⚠ grounding: {signal} — the judge ABSTAINed (nothing governs this ask)")
    ungrounded = value.get("ungrounded") or []
    gaps = value.get("coverage_gaps") or []
    print(f"\nungrounded claims ({len(ungrounded)}):")
    for c in ungrounded:
        print(f"  ✗ {c}")
    print(f"\ncoverage gaps ({len(gaps)}):")
    for c in gaps:
        print(f"  ? {c}")
    if value.get("judge_notes"):
        print(f"\njudge notes: {value['judge_notes']}")
    print("\n--- DRAFT ---")
    print(value.get("draft", ""))
    print("--- END DRAFT ---")


def _read_decision():
    """Prompt for a verdict; return the resume value (True / False / dict)."""
    raw = input("\napprove / reject / edit <json>: ").strip()
    if raw == "approve":
        return True
    if raw == "reject":
        return False
    if raw.startswith("edit "):
        return json.loads(raw.removeprefix("edit ").strip())
    print("  (unrecognised — treating as reject)")
    return False


def _extract_interrupts(chunk) -> list:
    """Pull Interrupt objects out of a `__interrupt__` updates-stream entry."""
    payload = chunk["__interrupt__"]
    return list(payload) if isinstance(payload, (list, tuple)) else [payload]


async def run(requirement: str) -> int:
    bootstrap()
    cfg = run_config(requirement)
    cfg["configurable"] = {"thread_id": str(uuid.uuid4())}  # constant across iterations

    async with AsyncSqliteSaver.from_conn_string(str(config.SQLITE_CHECKPOINT_PATH)) as checkpointer:
        await checkpointer.setup()
        graph = build_graph(checkpointer)

        stream_input = {"requirement": requirement}  # first run: plain dict
        while True:
            interrupts: list = []
            try:
                async for chunk in graph.astream(
                    stream_input,
                    config=cfg,
                    durability=config.DURABILITY_MODE,
                    stream_mode="updates",
                ):
                    if "__interrupt__" in chunk:
                        interrupts = _extract_interrupts(chunk)
                    else:
                        for node_name in chunk:
                            print(f"· {node_name}")
            except GraphInterrupt:
                # Defensive: if this build raises instead of surfacing on the stream,
                # read the pending interrupt from the snapshot below. Never treat it
                # as a failure.
                pass
            except Exception as exc:  # noqa: BLE001 - run-boundary fail-loud (I7/§5)
                print(
                    f"\nresearch failed — run aborted: {type(exc).__name__}: {exc}",
                    file=sys.stderr,
                )
                return 1

            snapshot = await graph.aget_state(cfg)
            if not snapshot.next:  # graph finished — no pending nodes
                final_output = snapshot.values.get("final_output")
                if final_output:
                    print(f"\n✓ spec written to {final_output}")
                else:
                    print("\n✓ run complete — no spec written (rejected/unapproved).")
                return 0

            # Paused at human_approval — render + collect the verdict.
            if not interrupts:
                interrupts = list(getattr(snapshot, "interrupts", []) or [])
            for intr in interrupts:
                _render_interrupt(getattr(intr, "value", intr))

            try:
                resume_val = _read_decision()
            except (EOFError, KeyboardInterrupt):
                print("\naborted by user (no spec written).")
                return 1
            stream_input = Command(resume=resume_val)


def main() -> None:
    parser = argparse.ArgumentParser(description="SpecForge — grounded, human-approved spec generation.")
    parser.add_argument("--requirement", required=True, help="The one-line business requirement.")
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args.requirement)))


if __name__ == "__main__":
    main()
