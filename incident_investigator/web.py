"""Small read-only web view for the evaluation scorecard and case pages.

The scorecard page lists every shipped case with its expected and actual
category, confidence, and pass or fail, and links to one diagnosis page
per case. A case page shows the full diagnosis: summary, evidence, scores,
runbook citations, proposed actions, and the data that would raise
confidence. The view reads the case files on each request and writes
nothing. It binds to loopback by default.
"""

from __future__ import annotations

import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import core, evaluate

_CSS = """
body { font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 960px;
       padding: 0 1rem; color: #111; }
h1 { font-size: 1.4rem; }
h2 { font-size: 1.1rem; margin-top: 2rem; }
table { border-collapse: collapse; width: 100%; }
th, td { border: 1px solid #ccc; padding: 0.4rem 0.6rem; text-align: left;
         font-size: 0.9rem; }
th { background: #eee; }
td.pass { color: #060; font-weight: bold; }
td.fail { color: #a00; font-weight: bold; }
p.note { color: #555; font-size: 0.9rem; }
ul { font-size: 0.95rem; }
"""


def _esc(value):
    if value is None:
        return ""
    return html.escape(str(value))


def _page(title, body):
    return (
        "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        f"<title>{_esc(title)}</title>\n<style>{_CSS}</style>\n</head>\n<body>\n"
        f"{body}\n</body>\n</html>\n"
    )


def render_scorecard(results):
    """Render the evaluation scorecard page for the given results."""
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    correct = sum(1 for r in results if r["category_match"])
    accuracy = (correct / total * 100) if total else 0.0
    rows = []
    for result in results:
        status = "PASS" if result["passed"] else "FAIL"
        cls = "pass" if result["passed"] else "fail"
        case_id = result["case_id"]
        rows.append(
            "<tr>"
            f"<td><a href=\"/cases/{_esc(case_id)}\">{_esc(case_id)}</a></td>"
            f"<td>{_esc(result['expected'])}</td>"
            f"<td>{_esc(result['actual'])}</td>"
            f"<td>{_esc(result['confidence'])}</td>"
            f"<td class=\"{cls}\">{status}</td>"
            "</tr>"
        )
    body = (
        "<h1>Incident Investigator scorecard</h1>\n"
        f"<p>Cases passed: {passed}/{total}</p>\n"
        f"<p>Category accuracy: {accuracy:.0f}% ({correct}/{total})</p>\n"
        "<table>\n<tr><th>Case</th><th>Expected</th><th>Actual</th>"
        "<th>Confidence</th><th>Result</th></tr>\n"
        + "\n".join(rows)
        + "\n</table>\n"
        "<p class=\"note\">Each case links to its diagnosis page. "
        "The view is read-only: it runs the investigator over the shipped "
        "case files and writes nothing.</p>\n"
    )
    return _page("Incident Investigator scorecard", body)


def _list_section(heading, items):
    if not items:
        return ""
    lines = "\n".join(f"<li>{_esc(item)}</li>" for item in items)
    return f"<h2>{_esc(heading)}</h2>\n<ul>\n{lines}\n</ul>\n"


def render_case_page(case, diagnosis, evaluation):
    """Render one diagnosis page for a case and its diagnosis."""
    case_id = case.get("id", diagnosis.case_id)
    scores = sorted(
        diagnosis.scores.items(), key=lambda item: item[1], reverse=True
    )
    score_rows = "\n".join(
        f"<tr><td>{_esc(name)}</td><td>{points}</td></tr>"
        for name, points in scores
    )
    citations = "\n".join(
        f"<li>runbooks/{_esc(c['file'])}, section "
        f"&ldquo;{_esc(c['section'])}&rdquo;</li>"
        for c in diagnosis.runbook_citations
    )
    actions = "\n".join(
        f"<li>{_esc(a['action'])} [requires_approval: true]</li>"
        for a in diagnosis.proposed_actions
    )
    status = "PASS" if evaluation["passed"] else "FAIL"
    cls = "pass" if evaluation["passed"] else "fail"
    body = (
        f"<p><a href=\"/\">&larr; Scorecard</a></p>\n"
        f"<h1>{_esc(case_id)}: {_esc(diagnosis.title)}</h1>\n"
        f"<p>Diagnosis: <strong>{_esc(diagnosis.category)}</strong> "
        f"(confidence: {_esc(diagnosis.confidence)})</p>\n"
        f"<p>Summary: {_esc(diagnosis.summary)}</p>\n"
        f"<p>Evaluation: expected {_esc(evaluation['expected'])}, "
        f"got {_esc(evaluation['actual'])} "
        f"<span class=\"{cls}\">{status}</span></p>\n"
        + _list_section("Evidence", diagnosis.evidence)
        + "<h2>Scores</h2>\n<table>\n"
        "<tr><th>Category</th><th>Points</th></tr>\n"
        + score_rows
        + "\n</table>\n"
        + (
            "<h2>Runbook sections</h2>\n<ul>\n" + citations + "\n</ul>\n"
            if citations
            else ""
        )
        + (
            "<h2>Proposed actions</h2>\n<ul>\n" + actions + "\n</ul>\n"
            "<p class=\"note\">Every proposed action requires human "
            "approval. The investigator never carries one out.</p>\n"
            if actions
            else "<h2>Proposed actions</h2>\n"
            "<p>None. No fault found.</p>\n"
        )
        + _list_section(
            "What would raise confidence", diagnosis.missing_data
        )
    )
    return _page(f"{case_id}: {diagnosis.title}", body)


def render_not_found(path):
    """Render a plain 404 page for an unknown path."""
    body = (
        "<h1>Not found</h1>\n"
        f"<p>No page at {_esc(path)}.</p>\n"
        "<p><a href=\"/\">Back to the scorecard</a></p>\n"
    )
    return _page("Not found", body)


def load_case_page(cases_dir, runbooks_dir, case_id):
    """Build the case page for one case id, or return None when unknown."""
    path = Path(cases_dir) / f"{case_id}.json"
    if not path.is_file():
        return None
    case = core.load_case(path)
    diagnosis = core.investigate_case(case, runbooks_dir=runbooks_dir)
    evaluation = evaluate.evaluate_case(case, runbooks_dir=runbooks_dir)
    return render_case_page(case, diagnosis, evaluation)


def make_handler(cases_dir, runbooks_dir):
    """Build a request handler that serves the scorecard and case pages."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, body):
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/":
                results = evaluate.run_evaluation(
                    cases_dir=cases_dir, runbooks_dir=runbooks_dir
                )
                self._send(200, render_scorecard(results))
                return
            if path.startswith("/cases/"):
                case_id = unquote(path[len("/cases/"):])
                if "/" in case_id or not case_id:
                    self._send(404, render_not_found(path))
                    return
                page = load_case_page(cases_dir, runbooks_dir, case_id)
                if page is None:
                    self._send(404, render_not_found(path))
                    return
                self._send(200, page)
                return
            self._send(404, render_not_found(path))

    return Handler


def parse_serve_args(argv):
    """Parse serve flags into (host, port). Raises ValueError on bad input."""
    host = "127.0.0.1"
    port = 8080
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--host" and index + 1 < len(argv):
            host = argv[index + 1]
            index += 2
        elif arg == "--port" and index + 1 < len(argv):
            try:
                port = int(argv[index + 1])
            except ValueError:
                raise ValueError(f"port must be a number, got {argv[index + 1]}")
            if not 1 <= port <= 65535:
                raise ValueError(f"port must be between 1 and 65535, got {port}")
            index += 2
        else:
            raise ValueError(f"unknown serve argument: {arg}")
    return host, port


def serve(host="127.0.0.1", port=8080, cases_dir=None, runbooks_dir=None):
    """Serve the scorecard and case pages until interrupted."""
    if cases_dir is None:
        cases_dir = evaluate.default_cases_dir()
    if runbooks_dir is None:
        runbooks_dir = core.default_runbooks_dir()
    server = ThreadingHTTPServer(
        (host, port), make_handler(cases_dir, runbooks_dir)
    )
    print(f"serving incident investigator on http://{host}:{server.server_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
