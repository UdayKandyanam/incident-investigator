from pathlib import Path

from incident_investigator import core

ROOT = Path(__file__).resolve().parent.parent
CASES_DIR = ROOT / "cases"
RUNBOOKS_DIR = ROOT / "runbooks"


def _case(case_id):
    return core.load_case(CASES_DIR / f"{case_id}.json")


def _diagnosis(case_id):
    return core.investigate_case(_case(case_id), runbooks_dir=RUNBOOKS_DIR)


def _snapshot_with_events(events, pods=None, nodes=None):
    return {
        "pods": pods or [],
        "events": events,
        "nodes": nodes or [],
    }


def test_probe_failure_case_is_high_confidence():
    diagnosis = _diagnosis("case-09-probe-failure")
    assert diagnosis.category == "probe_failure"
    assert diagnosis.confidence == "high"
    joined = "\n".join(diagnosis.evidence)
    assert "Liveness probe failed" in joined
    assert "statuscode: 500" in joined


def test_probe_failure_case_cites_the_probe_runbook():
    diagnosis = _diagnosis("case-09-probe-failure")
    files = {citation["file"] for citation in diagnosis.runbook_citations}
    assert "probe-failures.md" in files


def test_network_policy_case_is_high_confidence():
    diagnosis = _diagnosis("case-10-network-policy")
    assert diagnosis.category == "network_policy_fault"
    assert diagnosis.confidence == "high"
    joined = "\n".join(diagnosis.evidence)
    assert "connection timed out" in joined
    assert "payments-api" in joined


def test_network_policy_case_cites_the_network_policy_runbook():
    diagnosis = _diagnosis("case-10-network-policy")
    files = {citation["file"] for citation in diagnosis.runbook_citations}
    assert "network-policy-faults.md" in files


def test_liveness_probe_event_alone_scores_probe_failure():
    snapshot = _snapshot_with_events([
        {"reason": "Unhealthy", "type": "Warning",
         "object": "pod/api-abc",
         "message": "Liveness probe failed: HTTP probe failed with statuscode: 500"},
    ])
    scores = core.score_causes(core.collect_findings(snapshot))
    assert scores.get("probe_failure") == 7


def test_readiness_probe_event_alone_scores_probe_failure():
    snapshot = _snapshot_with_events([
        {"reason": "Unhealthy", "type": "Warning",
         "object": "pod/api-abc",
         "message": "Readiness probe failed: HTTP probe failed with statuscode: 503"},
    ])
    scores = core.score_causes(core.collect_findings(snapshot))
    assert scores.get("probe_failure") == 5


def test_unhealthy_event_without_a_probe_message_scores_nothing():
    snapshot = _snapshot_with_events([
        {"reason": "Unhealthy", "type": "Warning",
         "object": "pod/api-abc",
         "message": "Container runtime network not ready: NetworkReady=false"},
    ])
    scores = core.score_causes(core.collect_findings(snapshot))
    assert "probe_failure" not in scores


def test_running_but_not_ready_pod_scores_probe_failure():
    snapshot = _snapshot_with_events([], pods=[
        {"name": "api-abc", "phase": "Running", "ready": False,
         "containers": [{"name": "api", "reason": None, "state": "running",
                         "restart_count": 0}]},
    ])
    scores = core.score_causes(core.collect_findings(snapshot))
    assert scores.get("probe_failure") == 3


def test_connection_refused_event_scores_network_policy_fault():
    snapshot = _snapshot_with_events([
        {"reason": "Failed", "type": "Warning",
         "object": "pod/api-abc",
         "message": "api failed to reach db: dial tcp 10.0.0.5:5432: connect: connection refused"},
    ])
    scores = core.score_causes(core.collect_findings(snapshot))
    assert scores.get("network_policy_fault") == 5


def test_network_unavailable_node_scores_network_policy_fault():
    snapshot = _snapshot_with_events([], nodes=[
        {"name": "node-a1", "conditions": [
            {"type": "Ready", "status": "True"},
            {"type": "NetworkUnavailable", "status": "True"}]},
    ])
    scores = core.score_causes(core.collect_findings(snapshot))
    assert scores.get("network_policy_fault") == 4


def test_ambiguous_case_scores_neither_new_category():
    case = _case("case-08-ambiguous")
    findings = core.collect_findings(case["snapshot"])
    scores = core.score_causes(findings)
    assert "probe_failure" not in scores
    assert "network_policy_fault" not in scores


def test_new_categories_have_summaries_actions_and_query_terms():
    for category in ("probe_failure", "network_policy_fault"):
        assert core.SUMMARIES[category]
        assert core.PROPOSED_ACTIONS[category]
        assert core.QUERY_TERMS[category]
        assert category in core.CATEGORIES
