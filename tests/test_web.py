import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from incident_investigator import core, evaluate, web

ROOT = Path(__file__).resolve().parent.parent
CASES_DIR = ROOT / "cases"
RUNBOOKS_DIR = ROOT / "runbooks"


def _results():
    return evaluate.run_evaluation(cases_dir=CASES_DIR, runbooks_dir=RUNBOOKS_DIR)


def test_scorecard_lists_every_case_with_a_link():
    page = web.render_scorecard(_results())
    for result in _results():
        assert f'href="/cases/{result["case_id"]}"' in page
        assert result["expected"] in page
        assert result["actual"] in page
    assert "Cases passed: 10/10" in page
    assert "Category accuracy: 100% (10/10)" in page


def test_scorecard_marks_a_failed_case():
    results = _results()
    failed = dict(results[0])
    failed["passed"] = False
    failed["category_match"] = False
    failed["actual"] = "healthy_no_fault"
    page = web.render_scorecard([failed] + results[1:])
    assert "FAIL" in page
    assert "Cases passed: 9/10" in page
    assert "Category accuracy: 90% (9/10)" in page


def test_case_page_shows_diagnosis_and_evaluation():
    case = core.load_case(CASES_DIR / "case-02-crash-loop.json")
    diagnosis = core.investigate_case(case, runbooks_dir=RUNBOOKS_DIR)
    evaluation = evaluate.evaluate_case(case, runbooks_dir=RUNBOOKS_DIR)
    page = web.render_case_page(case, diagnosis, evaluation)
    assert "case-02-crash-loop" in page
    assert "crash_loop" in page
    assert "confidence: high" in page
    assert "restart count 14" in page
    assert "runbooks/crash-loops.md" in page
    assert "requires_approval: true" in page
    assert "expected crash_loop, got crash_loop" in page
    assert 'href="/"' in page
    assert "Scores" in page


def test_case_page_shows_missing_data_for_low_confidence_case():
    case = core.load_case(CASES_DIR / "case-08-ambiguous.json")
    diagnosis = core.investigate_case(case, runbooks_dir=RUNBOOKS_DIR)
    evaluation = evaluate.evaluate_case(case, runbooks_dir=RUNBOOKS_DIR)
    assert diagnosis.confidence == "low"
    page = web.render_case_page(case, diagnosis, evaluation)
    assert "What would raise confidence" in page
    assert "previous container logs" in page


def test_healthy_case_page_says_no_actions():
    case = core.load_case(CASES_DIR / "case-07-healthy.json")
    diagnosis = core.investigate_case(case, runbooks_dir=RUNBOOKS_DIR)
    evaluation = evaluate.evaluate_case(case, runbooks_dir=RUNBOOKS_DIR)
    page = web.render_case_page(case, diagnosis, evaluation)
    assert "No fault found" in page
    assert "Proposed actions" in page
    assert "requires_approval" not in page


def test_rendering_escapes_markup_in_case_text():
    case = core.load_case(CASES_DIR / "case-02-crash-loop.json")
    diagnosis = core.investigate_case(case, runbooks_dir=RUNBOOKS_DIR)
    diagnosis.title = "<script>alert(1)</script>"
    evaluation = evaluate.evaluate_case(case, runbooks_dir=RUNBOOKS_DIR)
    page = web.render_case_page(case, diagnosis, evaluation)
    assert "<script>" not in page
    assert "&lt;script&gt;" in page


def test_load_case_page_returns_none_for_unknown_id():
    assert web.load_case_page(CASES_DIR, RUNBOOKS_DIR, "case-99-nope") is None


def test_serve_args_defaults_and_flags():
    assert web.parse_serve_args([]) == ("127.0.0.1", 8080)
    assert web.parse_serve_args(["--host", "0.0.0.0", "--port", "9000"]) == (
        "0.0.0.0",
        9000,
    )


def test_serve_args_rejects_bad_port_and_unknown_flags():
    with pytest.raises(ValueError):
        web.parse_serve_args(["--port", "not-a-number"])
    with pytest.raises(ValueError):
        web.parse_serve_args(["--port", "0"])
    with pytest.raises(ValueError):
        web.parse_serve_args(["--port", "70000"])
    with pytest.raises(ValueError):
        web.parse_serve_args(["--bogus"])


@pytest.fixture
def live_server():
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), web.make_handler(CASES_DIR, RUNBOOKS_DIR)
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def _get(base, path):
    with urllib.request.urlopen(base + path) as response:
        return response.status, response.headers["Content-Type"], response.read().decode()


def test_server_serves_scorecard_and_case_page(live_server):
    status, content_type, body = _get(live_server, "/")
    assert status == 200
    assert content_type.startswith("text/html")
    assert "Incident Investigator scorecard" in body
    assert "case-02-crash-loop" in body

    status, _, body = _get(live_server, "/cases/case-02-crash-loop")
    assert status == 200
    assert "crash_loop" in body
    assert "restart count 14" in body


def test_server_returns_404_for_unknown_case_and_path(live_server):
    for path in ("/cases/case-99-nope", "/cases/../README.md", "/nope"):
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            _get(live_server, path)
        assert excinfo.value.code == 404
        assert "Not found" in excinfo.value.read().decode()
