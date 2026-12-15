# ADR 0001: Deterministic core first, LangGraph as orchestration only

Date: 2026-12-15
Status: Accepted

## Context

The investigator turns a case snapshot into a diagnosis in four steps:
collect findings from the snapshot, score candidate root causes, retrieve
the runbook sections that apply, and compose the diagnosis with a
confidence level and approval gated proposed actions. I wanted to use
LangGraph for the orchestration, because the steps form a natural graph
and later steps may branch, retry, or ask for more data. But the
diagnosis itself is the part that has to be explainable: when the tool
says crash_loop at high confidence, I need to point at the exact finding
rule and the exact score that produced that answer, and I need the same
case to give the same answer every time it runs.

I needed to decide where the logic lives before the graph grew around it,
so the graph could not quietly become the only path that produces a
diagnosis.

## Decision

All four steps live in `incident_investigator/core.py`, plain Python with
no dependencies: `collect_findings`, `score_causes` plus `pick_category`,
`retrieve_runbooks`, and `compose_diagnosis`. `investigate_case` runs
them in that order and returns the diagnosis. The CLI uses this path, and
it works with only the dev extra installed.

The LangGraph graph in `incident_investigator/graph.py` is orchestration
only. It has one node per step, and each node calls the same core
function, in the same order, on the same state. The graph adds no logic
of its own: no finding rule, no score, no retrieval query, and no
wording in the diagnosis comes from a graph node. Importing the graph
needs the optional agent extra (langgraph, langchain-core); the package
and the CLI work without it.

Two tests hold this split in place. `test_graph_matches_core_category`
runs both paths on the same cases and requires the same category and the
same confidence out of each. `test_core_module_has_no_execution_primitives`
checks the core source for subprocess, os.system, and kubectl, so the
read-only safety model stays true by construction rather than by promise.

Adding a step means writing it in the core first, with tests, then wiring
a node that calls it. A step that exists only in the graph is a bug, not a
shortcut.

## Consequences

A diagnosis can be explained line by line from the core source, and
running the same case twice gives the same diagnosis, which
`test_investigation_is_deterministic` checks. The core has no framework
dependency, so a LangGraph version change cannot change an answer or
break the CLI. The graph stays small and readable, because each node is a
one line call into the core.

The cost is duplication of shape: every step is named twice, once as a
core function and once as a graph node, and a new step needs a wire up in
both places. That is a small, visible cost, and the graph test catches a
step that was added to one side and not the other.

## Alternatives considered

One node per step with the logic inside the nodes, and the core removed. I
passed on it: the diagnosis would then need the agent extra to run at
all, and explaining an answer would mean tracing framework state instead
of reading four functions.

Letting a language model pick the category, with the rules as a fallback.
I passed on it: the model would make the answer unreproducible, and the
evaluation gate that requires 100 percent category accuracy on the case
set would stop meaning anything, since the same run could pass and fail
on different days. The rules are simple enough to write down, so I wrote
them down.

Building only the graph, with no deterministic path. I passed on it for
the same reason: the CLI, the tests, and the evaluation all need a path
that runs without an agent framework installed.
