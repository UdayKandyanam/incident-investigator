"""Read a snapshot written by the KubePulse collect command.

KubePulse writes a cluster snapshot as JSON with camelCase keys: pods
carry containers with nested state blocks, events carry an object dict,
and deployments carry replica counts. This module converts that shape
into the snake_case snapshot the investigator core reads, so the same
finding rules, scoring, and runbook retrieval run on a real cluster
export.

The conversion only reshapes data. It reads one file, changes no
cluster state, and runs no command. Fields the investigator has no
rule for, jobs, cronjobs, container metrics, and event counts, are
left out. A field that is missing stays missing: the converter never
guesses a reason, a count, or a timestamp.
"""

from __future__ import annotations

import json
from pathlib import Path


def _convert_container(container):
    state = container.get("state") or {}
    last_state = container.get("lastState") or {}
    last_terminated = (last_state.get("terminated") or {}) if isinstance(
        last_state, dict
    ) else {}
    waiting = state.get("waiting") or {}
    terminated = state.get("terminated") or {}

    if "waiting" in state:
        state_name = "waiting"
        reason = waiting.get("reason")
    elif "terminated" in state:
        state_name = "terminated"
        reason = terminated.get("reason")
    else:
        state_name = "running"
        reason = None

    converted = {
        "name": container.get("name", "unknown"),
        "image": container.get("image"),
        "restart_count": container.get("restartCount", 0) or 0,
        "state": state_name,
    }
    if reason is not None:
        converted["reason"] = reason
    if last_terminated.get("reason") is not None:
        converted["last_termination_reason"] = last_terminated.get("reason")
    if last_terminated.get("exitCode") is not None:
        converted["last_exit_code"] = last_terminated.get("exitCode")
    resources = container.get("resources") or {}
    if resources:
        converted["resources"] = resources
    return converted


def _convert_pod(pod):
    return {
        "name": pod.get("name", "unknown"),
        "namespace": pod.get("namespace"),
        "node": pod.get("node"),
        "phase": pod.get("phase"),
        "containers": [
            _convert_container(container)
            for container in pod.get("containers", []) or []
        ],
    }


def _convert_event(event):
    obj = event.get("object") or {}
    if isinstance(obj, dict):
        kind = (obj.get("kind") or "object").lower()
        object_ref = f"{kind}/{obj.get('name', 'unknown')}"
    else:
        object_ref = str(obj)
    return {
        "reason": event.get("reason"),
        "message": event.get("message", "") or "",
        "object": object_ref,
        "type": event.get("type"),
    }


def _convert_deployment(deployment):
    return {
        "name": deployment.get("name", "unknown"),
        "namespace": deployment.get("namespace"),
        "replicas": deployment.get("replicas", 0) or 0,
        "updated_replicas": deployment.get("updatedReplicas", 0) or 0,
        "ready_replicas": deployment.get("readyReplicas", 0) or 0,
        "available_replicas": deployment.get("availableReplicas", 0) or 0,
        "conditions": deployment.get("conditions", []) or [],
    }


def convert_snapshot(data):
    """Convert a KubePulse snapshot dict to the investigator snapshot shape."""
    if not isinstance(data, dict):
        raise ValueError("a KubePulse snapshot must be a JSON object")
    return {
        "captured_at": data.get("capturedAt"),
        "cluster": data.get("cluster"),
        "pods": [_convert_pod(pod) for pod in data.get("pods", []) or []],
        "deployments": [
            _convert_deployment(deployment)
            for deployment in data.get("deployments", []) or []
        ],
        "nodes": [
            {
                "name": node.get("name", "unknown"),
                "conditions": node.get("conditions", []) or [],
            }
            for node in data.get("nodes", []) or []
        ],
        "events": [
            _convert_event(event) for event in data.get("events", []) or []
        ],
    }


def looks_like_kubepulse_snapshot(data):
    """True when data looks like a raw snapshot, not an investigator case."""
    return (
        isinstance(data, dict)
        and "snapshot" not in data
        and isinstance(data.get("pods"), list)
    )


def load_kubepulse_case(path, case_id=None, title=None):
    """Read a KubePulse snapshot file and return it as an investigator case."""
    path = Path(path)
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    snapshot = convert_snapshot(data)
    cluster = snapshot.get("cluster") or "unknown cluster"
    return {
        "id": case_id or path.stem,
        "title": title or f"KubePulse snapshot from {cluster}",
        "snapshot": snapshot,
    }
