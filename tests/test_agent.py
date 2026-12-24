import time
from decimal import Decimal

import pytest

from quote_sim.agent import (
    MAX_REQUEST_CHARS,
    AgentPolicy,
    QuoteAgent,
    RequestedItem,
    VolumeRule,
    parse_request,
    resolve_product,
)
from quote_sim.audit import AuditLog
from quote_sim.interpret import NeedsClarification
from quote_sim.models import QuoteState
from quote_sim.pricing import ValidationError
from quote_sim.service import QuoteDesk

TEST_AGENT_POLICY = AgentPolicy(
    list_price_rule_id="test-list-price",
    requested_discount_rule_id="test-requested",
    volume_rules=(
        VolumeRule("test-volume-10", 10, Decimal("0.05")),
        VolumeRule("test-volume-50", 50, Decimal("0.15")),
    ),
)


def make_agent(desk: QuoteDesk) -> QuoteAgent:
    return QuoteAgent(desk, "agent-1", TEST_AGENT_POLICY)


def test_parse_accepts_quantity_first_and_product_first_entries() -> None:
    parsed = parse_request("3 x widget; cable 2\n4 sample-gadget")

    assert parsed.items == (
        RequestedItem(3, "widget"),
        RequestedItem(2, "cable"),
        RequestedItem(4, "sample-gadget"),
    )


def test_draft_merges_repeated_products(desk: QuoteDesk) -> None:
    draft = make_agent(desk).draft("5 x widget, widgets 7", price_list_version="test-v1")

    assert [(note.product_id, note.quantity) for note in draft.notes] == [("widget", 12)]


def test_parse_rejects_unreadable_entry() -> None:
    with pytest.raises(NeedsClarification, match="do not understand '#'"):
        parse_request("12 widgets #")


def test_parse_rejects_empty_request() -> None:
    with pytest.raises(NeedsClarification, match="could not find any products"):
        parse_request(" ,\n ; ")


def test_parse_rejects_zero_quantity() -> None:
    with pytest.raises(NeedsClarification, match="at least 1"):
        parse_request("0 x widget")


def test_request_exactly_at_char_limit_is_accepted_and_one_over_is_rejected() -> None:
    entry = "1 x widget"
    at_limit = entry + " " * (MAX_REQUEST_CHARS - len(entry))

    assert parse_request(at_limit).items == (RequestedItem(1, "widget"),)
    with pytest.raises(NeedsClarification, match="at most"):
        parse_request(at_limit + " ")


def test_quantity_at_threshold_gets_rule_and_one_below_gets_list_price() -> None:
    assert TEST_AGENT_POLICY.rule_for(10) == ("test-volume-10", Decimal("0.05"))
    assert TEST_AGENT_POLICY.rule_for(9) == ("test-list-price", Decimal("0"))


def test_highest_reached_threshold_wins() -> None:
    assert TEST_AGENT_POLICY.rule_for(60) == ("test-volume-50", Decimal("0.15"))


def test_duplicate_min_quantity_rules_are_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate min_quantity"):
        AgentPolicy(
            list_price_rule_id="test-list-price",
            requested_discount_rule_id="test-requested",
            volume_rules=(
                VolumeRule("rule-a", 10, Decimal("0.05")),
                VolumeRule("rule-b", 10, Decimal("0.10")),
            ),
        )


def test_draft_creates_agent_owned_quote_with_evidence_on_every_line(desk: QuoteDesk) -> None:
    draft = make_agent(desk).draft("12 x widget, cable 3", price_list_version="test-v1")

    view = desk.view("sales-1", draft.quote_id)
    assert view.state is QuoteState.DRAFT
    assert view.creator_id == "agent-1"
    assert [
        (line.product_id, line.price_list_version, line.discount_rule_id)
        for line in view.lines
    ] == [
        ("widget", "test-v1", "test-volume-10"),
        ("cable", "test-v1", "test-list-price"),
    ]


def test_unknown_product_fails_before_any_quote_is_created(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    with pytest.raises(NeedsClarification, match="unknown product 'gizmo'"):
        make_agent(desk).draft("2 x widget, 1 x gizmo", price_list_version="test-v1")

    assert desk.quote_ids == ()
    assert audit_log.entries == ()


PRODUCT_IDS = ("sample-widget", "sample-cable", "sample-support-plan")


def test_total_quantity_above_maximum_is_asked_before_creating_quote(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    # Each number is within the digit limit; only the multiplied total is too large.
    with pytest.raises(NeedsClarification, match="10800000 x widget is too many"):
        make_agent(desk).draft("900000 dozen widgets")

    assert desk.quote_ids == ()
    assert audit_log.entries == ()


def test_parse_understands_number_words_and_dozens() -> None:
    parsed = parse_request("a dozen widgets and twenty five cables and two dozen gadgets")

    assert parsed.items == (
        RequestedItem(12, "widgets"),
        RequestedItem(25, "cables"),
        RequestedItem(24, "gadgets"),
    )


def test_parse_extracts_discount_and_price_list_version() -> None:
    parsed = parse_request("20 widgets with a 10% discount using v2 prices")

    assert parsed.items == (RequestedItem(20, "widgets"),)
    assert parsed.discount_text == "10%"
    assert parsed.price_list_version == "v2"


def test_discount_between_products_is_asked_about_before_creating_quote(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    with pytest.raises(NeedsClarification, match="10% discount for every product"):
        make_agent(desk).draft("5 widgets at 10% off and 3 cables")

    assert desk.quote_ids == ()
    assert audit_log.entries == ()


def test_discount_after_last_product_applies_to_every_product(desk: QuoteDesk) -> None:
    # The browser page suggests this wording, so it must keep working without a question.
    draft = make_agent(desk).draft("twenty widgets and 3 cables with a 10% discount")

    assert [(note.product_id, note.discount) for note in draft.notes] == [
        ("widget", Decimal("0.1")),
        ("cable", Decimal("0.1")),
    ]


@pytest.mark.parametrize("text", ["-5 widgets", "widgets -5"])
def test_negative_quantity_is_asked_about(text: str) -> None:
    with pytest.raises(NeedsClarification, match="minus"):
        parse_request(text)


def test_dash_as_list_bullet_is_not_a_minus_sign() -> None:
    parsed = parse_request("- 5 widgets\n- 3 cables")

    assert parsed.items == (RequestedItem(5, "widgets"), RequestedItem(3, "cables"))


def test_long_run_of_digits_and_spaces_is_read_quickly() -> None:
    # The server answers other visitors only between regex matches, so one slow text delays them.
    text = "1" * 333 + " " * 666 + "z"

    start = time.thread_time()  # Our own work only, so a busy computer cannot fail the test.
    with pytest.raises(NeedsClarification):
        parse_request(text)

    assert time.thread_time() - start < 0.2


@pytest.mark.parametrize("text", ["I need a quote for widgets", "a new customer wants widgets"])
def test_article_before_quote_or_customer_is_not_a_quantity(text: str) -> None:
    # "a quote" says nothing about how many widgets, so the agent must not read it as one.
    with pytest.raises(NeedsClarification, match="how many widgets"):
        parse_request(text)


def test_a_quote_for_five_widgets_is_five_widgets() -> None:
    parsed = parse_request("I need a quote for 5 widgets")

    assert parsed.items == (RequestedItem(5, "widgets"),)


@pytest.mark.parametrize("text", ["5 widgets, .5% off", ".5 widgets"])
def test_number_starting_with_a_dot_is_asked_about(text: str) -> None:
    # The dot used to be dropped, which turned a 0.5% discount into 5%.
    with pytest.raises(NeedsClarification, match="write 0.5 instead of .5"):
        parse_request(text)


def test_superscript_digit_is_asked_about() -> None:
    # Python calls "\u00b2" (superscript 2) a digit, but int() cannot read it.
    with pytest.raises(NeedsClarification, match="do not understand"):
        parse_request("\u00b2 widgets")


@pytest.mark.parametrize("text", ["20-5 widgets", "20 5 widgets"])
def test_two_numbers_in_digits_are_not_added_together(text: str) -> None:
    with pytest.raises(NeedsClarification, match="which product is each quantity for"):
        parse_request(text)


def test_parse_ignores_polite_filler_and_punctuation() -> None:
    parsed = parse_request("Hello, can you quote 5 gadgets please?")

    assert parsed.items == (RequestedItem(5, "gadgets"),)


def test_vague_quantity_is_asked_about() -> None:
    with pytest.raises(NeedsClarification, match="'some' is not a number"):
        parse_request("some widgets")


@pytest.mark.parametrize("phrase", ["widget", "widgets", "sample-widget"])
def test_resolve_accepts_short_names_and_plurals(phrase: str) -> None:
    assert resolve_product(phrase, PRODUCT_IDS) == "sample-widget"


def test_typo_gets_close_match_suggestion() -> None:
    with pytest.raises(NeedsClarification, match="did you mean sample-widget"):
        resolve_product("widgts", PRODUCT_IDS)


def test_alias_shared_by_two_products_is_ambiguous() -> None:
    with pytest.raises(NeedsClarification, match="basic-plan or support-plan"):
        resolve_product("plan", ("basic-plan", "support-plan"))


def test_requested_discount_overrides_volume_rule_and_is_explained(desk: QuoteDesk) -> None:
    draft = make_agent(desk).draft(
        "12 widgets with a 20% discount", price_list_version="test-v1"
    )

    note = draft.notes[0]
    assert (note.discount, note.discount_rule_id) == (Decimal("0.2"), "test-requested")
    assert "customer asked for 20% off" in note.reason
    assert "would give 5% (test-volume-10)" in note.reason


def test_requested_discount_above_maximum_is_asked_before_creating_quote(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    with pytest.raises(NeedsClarification, match="above the 30% maximum"):
        make_agent(desk).draft("2 widgets with a 40% discount", price_list_version="test-v1")

    assert desk.quote_ids == ()
    assert audit_log.entries == ()


def test_conflicting_price_list_choice_is_asked_about(desk: QuoteDesk) -> None:
    with pytest.raises(NeedsClarification, match="mentions v2 but test-v1 is selected"):
        make_agent(desk).draft("3 widgets using v2 prices", price_list_version="test-v1")
