"""Local mode keeps runs across restarts and marks the runs a stopping server leaves unfinished.

The first server works on a three-probe run on a single worker, with a
Content Intelligence run queued behind it. As soon as the first probe has
an answer it is stopped, the way a client stops it when the user quits: the
second probe is then waiting for its provider and the third has not started.
The stopping server marks both runs itself, before the client's SIGTERM. The
second server, on the same data folder, must show the run partially
completed with the process_stopped reason and the first answer kept, and the
Content Intelligence run failed with the same reason.

Cost: two probes. The third probe and the queued Content Intelligence run
never reach a provider.
"""

from __future__ import annotations

import stat
import time

import anyio
import pytest

from e2e_support.checks import assert_uuid, probe_problems
from e2e_support.local_mcp import VISIBILITY_TERMINAL
from e2e_support.prereq import require_cheapest_platform

pytestmark = [pytest.mark.local, pytest.mark.providers, pytest.mark.anyio]

STATUS_TOOL = "get_sleepwalker_visibility_run_status"
CREATE_TOOL = "create_sleepwalker_visibility_run"
PROCESS_STOPPED = "process_stopped"
PROMPTS = [
    "Name one popular programming language.",
    "Name one popular code editor.",
    "Name one popular web browser.",
]


async def test_runs_survive_a_restart_and_a_stopped_run_keeps_its_results(local_server, e2e_settings, tmp_path):
    s = e2e_settings
    platform = require_cheapest_platform(s)
    # A Content Intelligence run needs both keys; without them the scenario
    # checks the AI Visibility run only.
    with_content_run = s.has_keys("OPENAI_API_KEY", "PERPLEXITY_API_KEY")
    # Not created yet: the server creates its data folder itself.
    data_dir = tmp_path / "home" / ".sleepwalker"

    async with local_server(data_dir=data_dir, extra_env={"SLEEPWALKER_MAX_WORKERS": "1"}, label="first") as server:
        created = (
            await server.call(
                CREATE_TOOL,
                {"url": s.page_url, "target_entity": s.brand, "platforms": [platform], "prompts": PROMPTS},
            )
        )["visibility_run"]
        run_id = assert_uuid(created["run_id"], "run_id")
        content_id = None
        if with_content_run:
            # Queued behind the three probes on the only worker.
            queued_content = (
                await server.call("create_sleepwalker_content_run", {"url": s.page_url, "analysis_depth": "score"})
            )["content_run"]
            content_id = assert_uuid(queued_content["run_id"], "run_id")

        # Stop as soon as the first answer is in, while the second probe waits for its provider.
        deadline = time.monotonic() + s.run_timeout
        while True:
            before_stop = await server.call(STATUS_TOOL, {"run_id": run_id, "include_probes": True})
            if before_stop["succeeded_probe_count"] >= 1 or before_stop["status"] in VISIBILITY_TERMINAL:
                break
            assert time.monotonic() < deadline, f"no probe finished within {s.run_timeout:.0f}s"
            await anyio.sleep(0.25)
        assert before_stop["status"] == "running", (
            f"the run ended {before_stop['status']} before the stop: {probe_problems(before_stop['probes'])}"
        )
        # Leaving the block closes the server's stdin: the client went away mid-run.

    first_log = server.stderr_text()
    assert "Traceback" not in first_log
    # The stopping server marked its unfinished runs itself before it exited.
    stopped_count = 2 if with_content_run else 1
    assert f"Marked {stopped_count} unfinished run" in first_log and PROCESS_STOPPED in first_log, first_log[-2000:]

    # The data folder and database are private to the user.
    assert stat.S_IMODE(data_dir.stat().st_mode) & 0o077 == 0, oct(data_dir.stat().st_mode)
    database = data_dir / "sleepwalker.db"
    assert database.is_file()
    assert stat.S_IMODE(database.stat().st_mode) & 0o077 == 0, oct(database.stat().st_mode)

    async with local_server(data_dir=data_dir, label="second") as server:
        runs = await server.call("list_sleepwalker_visibility_runs", {})
        stopped = await server.call(STATUS_TOOL, {"run_id": run_id, "include_probes": True})
        full = await server.call(STATUS_TOOL, {"run_id": run_id, "include_results": True})
        answer = await server.call("get_sleepwalker_prompt_response", {"run_id": run_id, "result_index": 0})
        content_status = None
        if content_id:
            content_status = await server.call("get_sleepwalker_content_run_status", {"run_id": content_id})
        summaries = await server.call("get_sleepwalker_summaries", {})

    # The second server found nothing left to mark.
    assert "because the process running them stopped" not in server.stderr_text()

    # The stopped run kept the answers that came back before the stop: it is
    # partially completed, with the reason, in the list and the status.
    by_id = {item["run_id"]: item for item in runs["runs"]}
    assert set(by_id) == {run_id}
    assert by_id[run_id]["status"] == "partially_completed"
    assert by_id[run_id].get("error_code") == PROCESS_STOPPED
    assert stopped["status"] == "partially_completed"
    assert stopped.get("error_code") == PROCESS_STOPPED
    assert "stopped" in (stopped.get("error_message") or "")
    assert "idempotency key" in stopped["error_message"]
    assert stopped["queued_probe_count"] == stopped["running_probe_count"] == 0
    probes = stopped["probes"]
    assert len(probes) == 3
    assert not [probe for probe in probes if probe["status"] in {"queued", "running"}], probes
    succeeded = [probe for probe in probes if probe["status"] == "succeeded"]
    assert succeeded and stopped["succeeded_probe_count"] == len(succeeded) < 3, probes
    # The probe that waited for its provider ended errored; the one that never
    # started was cancelled. Both carry the reason.
    unfinished = [probe for probe in probes if probe["status"] != "succeeded"]
    for probe in unfinished:
        assert probe["status"] in {"errored", "cancelled"} and probe["error_code"] == PROCESS_STOPPED, probe
    assert [probe for probe in unfinished if probe["started_at"] is None and probe["status"] == "cancelled"], probes
    # The result stays readable and is offered as the next step.
    assert stopped["next_action"]["type"] == "fetch_result"
    results = full["ca_result"]["results"]
    answered = [result for result in results if (result.get("response_text") or "").strip()]
    assert len(answered) == len(succeeded), results
    assert answer["response_text"] == results[0]["response_text"][:12000]
    assert stopped["summary"]["total_prompts"] == len(succeeded)

    # The summary compares only what finished: the run has a mention rate.
    rows = {row["run_id"]: row for row in summaries["summaries"]}
    assert rows[run_id]["status"] == "partially_completed"
    assert rows[run_id]["mention_rate"] is not None

    if content_status is not None:
        # The queued Content Intelligence run never started and failed with the same code.
        assert content_status["status"] == "failed"
        assert content_status.get("error_code") == PROCESS_STOPPED
        assert "stopped before this run finished" in (content_status.get("error_message") or "")
        assert "stopped before this run finished" in (content_status.get("explanation") or "")
        assert content_status["started_at"] is None
        assert content_status["next_action"]["type"] == "explain_terminal_status"
        assert content_id in rows
        assert rows[content_id]["overall_score"] is None and rows[content_id]["meaningful_change"] is False
