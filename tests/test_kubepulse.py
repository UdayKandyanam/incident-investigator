"""Tests for reading a snapshot written by the KubePulse collect command.

The fixture is a copy of the KubePulse example snapshot, the exact JSON
shape collect writes: camelCase keys, containers with nested state
blocks, events with an object dict, and replica counts on deployments.
"""

from pathlib import Path

import pytest

from incident_investigator import core, kubepulse  # noqa: E402
from incident_investigator.__main__ import main  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RUNBOOKS_DIR = ROOT / "runbooks"
FIXTURE = ROOT / "tests" / "fixtures" / "kubepulse-snapshot.json"


def test_convert_crash_loop_container():
    snapshot = kubepulse.convert_snapshot(
        {
            "cluster": "demo-cluster",
            "pods": [
                {
                    "name": "api-abc",
                    "namespace": "shop",
                    "node": "node-01",
                    "phase": "Running",
                    "containers": [
                        {
                            "name": "api",
                            "image": "registry.example.com/shop/api:v1.0.0",
                            "restartCount": 14,
                            "state": {
                                "waiting": {"reason": "CrashLoopBackOff"}
                            },
                            "lastState": {
                                "terminated": {"reason": "Error", "exitCode": 1}
                            },
                            "resources": {
                                "limits": {"cpu": "1", "memory": "512Mi"}
                            },
                        }
                    ],
                }
            ],
        }
    )
    container = snapshot["pods"][0]["containers"][0]
    assert container["reason"] == "CrashLoopBackOff"
    assert container["restart_count"] == 14
    assert container["state"] == "waiting"
    assert container["last_termination_reason"] == "Error"
    assert container["last_exit_code"] == 1
    assert container["resources"]["limits"]["memory"] == "512Mi"


def test_convert_oom_container_keeps_last_state():
    snapshot = kubepulse.convert_snapshot(
        {
            "pods": [
                {
                    "name": "worker-abc",
                    "namespace": "batch",
                    "phase": "Running",
                    "containers": [
                        {
                            "name": "worker",
                            "image": "registry.example.com/batch/worker:v0.9.3",
                            "restartCount": 6,
                            "state": {"running": {}},
                            "lastState": {
                                "terminated": {
                                    "reason": "OOMKilled",
                                    "exitCode": 137,
                                }
                            },
                            "resources": {
                                "limits": {"cpu": "1", "memory": "512Mi"}
                            },
                        }
                    ],
                }
            ]
        }
    )
    container = snapshot["pods"][0]["containers"][0]
    assert container["state"] == "running"
    assert "reason" not in container
    assert container["last_termination_reason"] == "OOMKilled"
    assert container["last_exit_code"] == 137


def test_convert_event_object_dict_becomes_a_reference():
    snapshot = kubepulse.convert_snapshot(
        {
            "events": [
                {
                    "reason": "FailedScheduling",
                    "message": "0/3 nodes are available: 3 Insufficient cpu.",
                    "object": {
                        "kind": "Pod",
                        "name": "report-job-abc",
                        "namespace": "batch",
                    },
                    "type": "Warning",
                }
            ]
        }
    )
    event = snapshot["events"][0]
    assert event["object"] == "pod/report-job-abc"
    assert event["reason"] == "FailedScheduling"


def test_convert_deployment_and_node_fields():
    snapshot = kubepulse.convert_snapshot(
        {
            "deployments": [
                {
                    "name": "checkout",
                    "namespace": "shop",
                    "replicas": 3,
                    "updatedReplicas": 1,
                    "readyReplicas": 2,
                    "availableReplicas": 2,
                }
            ],
            "nodes": [
                {
                    "name": "node-02",
                    "conditions": [
                        {"type": "MemoryPressure", "status": "True"}
                    ],
                }
            ],
        }
    )
    deployment = snapshot["deployments"][0]
    assert deployment["replicas"] == 3
    assert deployment["ready_replicas"] == 2
    assert deployment["available_replicas"] == 2
    assert snapshot["nodes"][0]["conditions"][0]["type"] == "MemoryPressure"


def test_convert_empty_snapshot_stays_silent():
    snapshot = kubepulse.convert_snapshot({})
    assert snapshot["pods"] == []
    assert snapshot["events"] == []
    assert snapshot["nodes"] == []
    assert snapshot["deployments"] == []


def test_convert_rejects_a_non_object():
    with pytest.raises(ValueError):
        kubepulse.convert_snapshot(["not", "a", "snapshot"])


def test_load_kubepulse_case_names_the_file_and_cluster():
    case = kubepulse.load_kubepulse_case(FIXTURE)
    assert case["id"] == "kubepulse-snapshot"
    assert "demo-cluster" in case["title"]
    assert case["snapshot"]["cluster"] == "demo-cluster"
    assert len(case["snapshot"]["pods"]) == 6


def test_investigate_converted_fixture():
    case = kubepulse.load_kubepulse_case(FIXTURE)
    diagnosis = core.investigate_case(case, runbooks_dir=RUNBOOKS_DIR)
    # Two pressured nodes outvote the single OOM kill and the crash loop.
    assert diagnosis.category == "node_pressure"
    assert diagnosis.confidence == "medium"
    assert any("node-02 reports MemoryPressure" in item for item in diagnosis.evidence)
    assert diagnosis.runbook_citations
    assert all(
        action["requires_approval"] for action in diagnosis.proposed_actions
    )


def test_graph_matches_core_on_converted_fixture():
    pytest.importorskip("langgraph", reason="graph parity needs the agent extra")
    from incident_investigator.graph import run_graph

    case = kubepulse.load_kubepulse_case(FIXTURE)
    expected = core.investigate_case(case, runbooks_dir=RUNBOOKS_DIR)
    via_graph = run_graph(case, runbooks_dir=RUNBOOKS_DIR)
    assert via_graph.category == expected.category
    assert via_graph.confidence == expected.confidence


def test_cli_investigates_with_from_kubepulse_flag(capsys):
    assert main(["investigate", str(FIXTURE), "--from-kubepulse"]) == 0
    out = capsys.readouterr().out
    assert "Diagnosis: node_pressure (confidence: medium)" in out
    assert "Case: kubepulse-snapshot" in out


def test_cli_without_flag_points_at_the_flag(capsys):
    assert main(["investigate", str(FIXTURE)]) == 2
    err = capsys.readouterr().err
    assert "--from-kubepulse" in err


def test_kubepulse_module_has_no_execution_primitives():
    source = (ROOT / "incident_investigator" / "kubepulse.py").read_text(
        encoding="utf-8"
    )
    for banned in ("subprocess", "os.system", "kubectl"):
        assert banned not in source, f"kubepulse.py must not reference {banned}"
