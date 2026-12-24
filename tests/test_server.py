import json
import re
import socket
import time
from collections.abc import Iterator
from html.parser import HTMLParser
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread, Timer, enumerate as running_threads
from typing import Any

import pytest

from server.app import (
    CONNECTION_DEADLINE_SECONDS,
    MAX_REQUEST_BYTES,
    REQUEST_TIMEOUT_SECONDS,
    QuoteSimHandler,
    listen_address,
)
from server.scenario import MAX_STEPS, StepFormatError, replay

AGENT_DRAFT = {"action": "agent_draft", "actor": "agent-01", "request": "60 x sample-widget"}
SUBMIT = {"action": "submit", "actor": "sales-01", "quote_id": "Q-0001"}
REJECT = {"action": "reject", "actor": "manager-01", "quote_id": "Q-0001"}


# ----- replay, without HTTP -------------------------------------------------------------------


def test_same_steps_replay_to_identical_audit_log() -> None:
    steps = [AGENT_DRAFT, SUBMIT]

    first = replay(steps).desk.audit_entries
    second = replay(steps).desk.audit_entries

    assert first == second
    assert first[0].timestamp != first[1].timestamp


def test_refused_step_is_reported_and_replay_continues() -> None:
    result = replay(
        [
            AGENT_DRAFT,
            SUBMIT,
            {"action": "approve", "actor": "sales-01", "quote_id": "Q-0001"},
            {"action": "approve", "actor": "manager-01", "quote_id": "Q-0001"},
        ]
    )

    assert [step.ok for step in result.steps] == [True, True, False, True]
    assert "sales cannot perform approve_quote" in result.steps[2].message
    assert result.steps[3].message == "Q-0001 is now approved"


def test_malformed_step_rejects_whole_request() -> None:
    bad_line = {
        "action": "add_line",
        "actor": "sales-01",
        "quote_id": "Q-0001",
        "product_id": "sample-widget",
        "quantity": 2.5,
        "discount": "0",
    }

    with pytest.raises(StepFormatError, match="step 1: quantity must be an integer"):
        replay([AGENT_DRAFT, bad_line])


def test_unknown_action_is_rejected() -> None:
    with pytest.raises(StepFormatError, match="unknown action"):
        replay([{"action": "delete_audit_log", "actor": "manager-01"}])


def test_exactly_max_steps_is_accepted_and_one_more_is_rejected() -> None:
    harmless = {"action": "submit", "actor": "sales-01", "quote_id": "Q-9999"}

    assert len(replay([harmless] * MAX_STEPS).steps) == MAX_STEPS
    with pytest.raises(StepFormatError, match=f"at most {MAX_STEPS} steps"):
        replay([harmless] * (MAX_STEPS + 1))


def test_discount_text_with_percent_sign_becomes_exact_fraction() -> None:
    result = replay(
        [
            {"action": "agent_draft", "actor": "agent-01", "request": "1 x sample-cable"},
            {
                "action": "add_line",
                "actor": "sales-01",
                "quote_id": "Q-0001",
                "product_id": "sample-widget",
                "quantity": 1,
                "discount": "12.5%",
            },
        ]
    )

    line = result.desk.view("sales-01", "Q-0001").lines[1]
    assert str(line.discount) == "0.125"


# ----- HTTP -----------------------------------------------------------------------------------


@pytest.fixture
def port() -> Iterator[int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), QuoteSimHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def request(
    port: int,
    method: str,
    path: str,
    body: bytes | None = None,
    content_type: str = "application/json",
) -> tuple[int, dict[str, str], bytes]:
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Content-Type": content_type} if body is not None else {}
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    result = response.status, dict(response.getheaders()), response.read()
    connection.close()
    return result


def post_replay(port: int, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    status, _, body = request(port, "POST", "/api/replay", json.dumps(payload).encode())
    return status, json.loads(body)


def test_page_and_assets_are_served_with_security_headers(port: int) -> None:
    for path, content_type in [
        ("/", "text/html"),
        ("/app.js", "text/javascript"),
        ("/styles.css", "text/css"),
    ]:
        status, headers, _ = request(port, "GET", path)

        assert status == 200
        assert headers["Content-Type"].startswith(content_type)
        assert "script-src 'self'" in headers["Content-Security-Policy"]
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["Strict-Transport-Security"].startswith("max-age=")


def test_path_outside_whitelist_returns_404(port: int) -> None:
    status, _, body = request(port, "GET", "/../data/cost_sheet.json")

    assert status == 404
    assert b"7.00" not in body


class LinkCollector(HTMLParser):
    """Collects the attributes of every <a> tag, so tests check links the way a browser reads them,
    not by searching the raw text."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self.links.append({name: value or "" for name, value in attrs})


def page_links(port: int) -> list[dict[str, str]]:
    _, _, body = request(port, "GET", "/")
    collector = LinkCollector()
    collector.feed(body.decode("utf-8"))
    return collector.links


def test_page_links_to_its_thanhs_city_building(port: int) -> None:
    hrefs = [link.get("href") for link in page_links(port)]

    assert "https://thanhcity.onrender.com/#khu-lam-viec" in hrefs


def test_links_to_other_sites_open_in_new_tab_without_opener(port: int) -> None:
    external = [
        link for link in page_links(port) if link.get("href", "").startswith(("http://", "https://"))
    ]

    assert external
    for link in external:
        assert link.get("target") == "_blank", link["href"]
        assert "noopener" in link.get("rel", "").split(), link["href"]


def test_audit_table_can_be_reached_with_the_keyboard(port: int) -> None:
    # On a narrow screen the table scrolls sideways, and the arrow keys only scroll what has focus.
    _, _, page = request(port, "GET", "/")
    wrapper = re.search(r'<div ([^>]*)>\s*<table id="audit"', page.decode("utf-8"))
    assert wrapper is not None

    assert 'tabindex="0"' in wrapper[1]
    assert 'role="region"' in wrapper[1]
    assert 'aria-label="' in wrapper[1]


def test_example_request_shown_on_the_page_is_understood(port: int) -> None:
    # Read from the page itself, so the example and the price lists cannot drift apart again.
    _, _, page = request(port, "GET", "/")
    example = re.search(r'Plain English works: "([^"]+)"', " ".join(page.decode("utf-8").split()))
    assert example is not None

    status, body = post_replay(
        port, {"viewer": "sales-01", "steps": [{**AGENT_DRAFT, "request": example[1]}]}
    )

    assert status == 200, body
    assert len(body["quotes"][0]["lines"]) == 2


def test_catalog_lists_users_and_price_lists_but_no_costs(port: int) -> None:
    status, _, body = request(port, "GET", "/api/catalog")
    catalog = json.loads(body)

    assert status == 200
    assert {user["user_id"] for user in catalog["users"]} >= {"agent-01", "manager-01"}
    assert [price_list["version"] for price_list in catalog["price_lists"]] == ["v1", "v2", "v3"]
    text = body.decode()
    assert "unit_cost" not in text
    # No value from data/cost_sheet.json may leak (none of them is also a sale price).
    for secret in ("7.00", "30.00", "1.20", "40.00"):
        assert secret not in text


def test_replay_shows_cost_to_manager_but_not_viewer(port: int) -> None:
    _, as_manager = post_replay(port, {"viewer": "manager-01", "steps": [AGENT_DRAFT]})
    _, as_viewer = post_replay(port, {"viewer": "viewer-01", "steps": [AGENT_DRAFT]})

    assert as_manager["quotes"][0]["total_margin"] == "192.00"
    assert as_manager["quotes"][0]["lines"][0]["unit_cost"] == "7.00"
    assert as_viewer["quotes"][0]["total_margin"] is None
    assert as_viewer["quotes"][0]["lines"][0]["unit_cost"] is None


def test_money_values_are_sent_as_strings(port: int) -> None:
    _, result = post_replay(port, {"viewer": "sales-01", "steps": [AGENT_DRAFT]})
    quote = result["quotes"][0]

    assert (quote["subtotal"], quote["vat"], quote["total"]) == ("612.00", "61.20", "673.20")
    assert quote["lines"][0]["unit_price"] == "12.00"


def test_unknown_viewer_returns_400(port: int) -> None:
    status, result = post_replay(port, {"viewer": "intruder-1", "steps": []})

    assert status == 400
    assert "unknown user" in result["error"]


def test_reject_step_without_reason_field_returns_400(port: int) -> None:
    reject = {"action": "reject", "actor": "manager-01", "quote_id": "Q-0001"}

    status, result = post_replay(
        port, {"viewer": "manager-01", "steps": [AGENT_DRAFT, SUBMIT, reject]}
    )

    assert status == 400
    assert "reason must be a string" in result["error"]


def test_non_json_content_type_returns_400(port: int) -> None:
    status, _, body = request(
        port, "POST", "/api/replay", b"viewer=sales-01", "application/x-www-form-urlencoded"
    )

    assert status == 400
    assert "application/json" in json.loads(body)["error"]


def test_body_at_size_limit_is_accepted_and_one_byte_over_is_rejected(port: int) -> None:
    payload = json.dumps({"viewer": "sales-01", "steps": []})
    at_limit = payload + " " * (MAX_REQUEST_BYTES - len(payload))

    status_at_limit, _, _ = request(port, "POST", "/api/replay", at_limit.encode())
    status_over, _, body = request(port, "POST", "/api/replay", (at_limit + " ").encode())

    assert status_at_limit == 200
    assert status_over == 400
    assert "too large" in json.loads(body)["error"]


def test_nan_in_request_body_returns_400(port: int) -> None:
    status, _, body = request(
        port, "POST", "/api/replay", b'{"viewer": "sales-01", "steps": [], "x": NaN}'
    )

    assert status == 400
    assert "not valid JSON" in json.loads(body)["error"]


def test_deeply_nested_json_is_rejected_with_400(port: int) -> None:
    depth = 20_000  # About 40 KB: under the size limit.
    body = b'{"viewer": "sales-01", "steps": ' + b"[" * depth + b"]" * depth + b"}"

    status, _, response = request(port, "POST", "/api/replay", body)

    # Only the status is checked, not the message. Python 3.14 sizes the parser's limit by the
    # thread's real stack: on Windows (about 1 MB) parsing fails with RecursionError ("not valid
    # JSON"); on Linux (8 MB) it succeeds and the steps are refused as malformed. Either way the
    # client must get a 400, never a dropped connection.
    assert status == 400
    assert "error" in json.loads(response)


@pytest.mark.parametrize(
    "payload",
    [
        {"viewer": "\ud83d", "steps": []},
        {"viewer": "sales-01", "steps": [{**SUBMIT, "actor": "\ud83d"}]},
        {
            "viewer": "sales-01",
            "steps": [AGENT_DRAFT, SUBMIT, {**REJECT, "reason": "Too high \ud83d"}],
        },
    ],
    ids=["viewer", "actor", "rejection reason"],
)
def test_half_an_emoji_returns_400(port: int, payload: dict[str, Any]) -> None:
    status, body = post_replay(port, payload)

    assert status == 400
    assert "not valid JSON" in body["error"]


def test_number_with_a_huge_exponent_returns_400(port: int) -> None:
    status, _, body = request(
        port,
        "POST",
        "/api/replay",
        b'{"viewer": "sales-01", "steps": [], "x": 1e99999999999999999999}',
    )

    assert status == 400
    assert "not valid JSON" in json.loads(body)["error"]


def test_content_length_with_thousands_of_digits_returns_400(port: int) -> None:
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("POST", "/api/replay", headers={"Content-Length": "9" * 5000})
    response = connection.getresponse()

    assert response.status == 400
    assert "too large" in json.loads(response.read())["error"]
    connection.close()


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_address_that_cannot_be_read_returns_400(port: int, method: str) -> None:
    # A raw socket, because HTTPConnection refuses to send this address.
    with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
        client.sendall(f"{method} http://[ HTTP/1.0\r\n\r\n".encode())
        with client.makefile("rb") as answer:
            head, _, body = answer.read().partition(b"\r\n\r\n")

    assert b" 400 " in head.splitlines()[0]
    assert "address" in json.loads(body)["error"]


def test_whole_emoji_in_rejection_reason_is_kept(port: int) -> None:
    reason = "Too high \U0001f642"

    status, body = post_replay(
        port,
        {"viewer": "sales-01", "steps": [AGENT_DRAFT, SUBMIT, {**REJECT, "reason": reason}]},
    )

    assert status == 200
    assert body["quotes"][0]["rejection_reason"] == reason


def test_slow_client_is_disconnected_after_timeout(
    port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The standard library default is None (wait forever), so this line fails without the fix.
    assert QuoteSimHandler.timeout == REQUEST_TIMEOUT_SECONDS
    # A short timeout keeps the test fast; the server reads it when the connection opens.
    monkeypatch.setattr(QuoteSimHandler, "timeout", 0.5)
    with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
        client.sendall(b"GET / HTTP/1.0\r\n")  # The request line, then the headers never finish.

        # The server closes the connection without answering. If it kept waiting, recv would
        # raise TimeoutError after our own 5 seconds and the test would fail.
        assert client.recv(1024) == b""


def test_dripping_client_is_disconnected_at_connection_deadline(
    port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert QuoteSimHandler.connection_deadline == CONNECTION_DEADLINE_SECONDS
    # Only the deadline is shortened. The idle timeout stays at 10 seconds, longer than this test
    # runs, so it cannot be what disconnects the client.
    monkeypatch.setattr(QuoteSimHandler, "connection_deadline", 0.5)
    disconnected = False
    give_up_at = time.monotonic() + 5
    with socket.create_connection(("127.0.0.1", port), timeout=0.1) as client:
        client.sendall(b"GET / HTTP/1.0\r\nX-Slow: ")
        while not disconnected and time.monotonic() < give_up_at:
            try:
                client.sendall(b"a")
                disconnected = client.recv(1024) == b""
            except TimeoutError:
                pass  # Still connected and waiting for us: send one more byte.
            except ConnectionError:
                disconnected = True  # Some systems report the cut as a reset.

    assert disconnected


def test_cut_connection_leaves_no_traceback(
    port: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(QuoteSimHandler, "connection_deadline", 0.3)
    with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
        # The promised body never comes, so the server cuts the connection.
        client.sendall(b"POST /api/replay HTTP/1.0\r\nContent-Length: 100\r\n\r\n")
        assert client.recv(1024) == b""

    give_up_at = time.monotonic() + 5
    while any("process_request_thread" in thread.name for thread in running_threads()):
        assert time.monotonic() < give_up_at, "the server thread did not end"
        time.sleep(0.01)
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    ("method", "path", "expected"), [("POST", "/api/nope", b"404"), ("PUT", "/api/replay", b"501")]
)
def test_refused_request_is_answered_even_if_its_body_arrives_late(
    port: int, method: str, path: str, expected: bytes
) -> None:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
        client.sendall(f"{method} {path} HTTP/1.0\r\nContent-Length: 2000\r\n\r\n".encode())
        for _ in range(2):
            time.sleep(0.05)  # By now the server has answered, without reading the body.
            client.sendall(b"x" * 1000)
        answer = client.recv(1024)

    assert answer.split()[1] == expected


def test_head_request_gets_the_headers_of_the_page_without_its_body(port: int) -> None:
    # Some link checkers ask with HEAD; an error there makes a working link look broken.
    _, page_headers, page = request(port, "GET", "/")

    status, headers, body = request(port, "HEAD", "/")

    assert (status, body) == (200, b"")
    assert headers["Content-Length"] == page_headers["Content-Length"] == str(len(page))


def test_finished_request_leaves_no_deadline_timer_running(port: int) -> None:
    status, _, _ = request(port, "GET", "/")

    # The client gets its answer just before the server thread finishes, so allow it a moment.
    give_up_at = time.monotonic() + 5
    while any(isinstance(thread, Timer) for thread in running_threads()):
        assert time.monotonic() < give_up_at, "the deadline timer was not cancelled"
        time.sleep(0.01)
    assert status == 200


def ambiguous_line(**extra: str) -> dict[str, Any]:
    return {
        "action": "add_line",
        "actor": "sales-01",
        "quote_id": "Q-0001",
        "product_id": "sample-cable",
        "quantity": 2,
        "discount": "0.3",
        **extra,
    }


def test_ambiguous_discount_returns_422_with_both_readings(port: int) -> None:
    status, result = post_replay(
        port, {"viewer": "sales-01", "steps": [AGENT_DRAFT, ambiguous_line()]}
    )

    assert status == 422
    assert result["clarify"]["step"] == 1
    assert [(option["label"], option["discount_unit"]) for option in result["clarify"]["options"]] == [
        ("30% (fraction 0.3)", "fraction"),
        ("0.3%", "percent"),
    ]


def test_answering_with_discount_unit_runs_the_step(port: int) -> None:
    status, result = post_replay(
        port,
        {"viewer": "sales-01", "steps": [AGENT_DRAFT, ambiguous_line(discount_unit="fraction")]},
    )

    assert status == 200
    assert result["steps"][1]["ok"] is True
    assert result["quotes"][0]["lines"][1]["discount_percent"] == "30"


@pytest.mark.parametrize("discount", ["1e999999999", "1e-999990%"])
def test_extreme_discount_exponent_gets_a_short_question(port: int, discount: str) -> None:
    status, _, body = request(
        port,
        "POST",
        "/api/replay",
        json.dumps(
            {"viewer": "sales-01", "steps": [AGENT_DRAFT, ambiguous_line(discount=discount)]}
        ).encode(),
    )

    # Before the limit, "1e-999990%" was accepted and printed back as a million digits.
    assert status == 422
    assert len(body) < 1000


def test_server_on_own_computer_accepts_only_local_connections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PORT", raising=False)

    assert listen_address() == ("127.0.0.1", 8000)


def test_server_on_hosting_platform_accepts_outside_connections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PORT", "10000")  # Render sets PORT and connects from outside.

    assert listen_address() == ("0.0.0.0", 10000)
