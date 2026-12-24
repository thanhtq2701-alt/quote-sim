from decimal import Decimal

import pytest

from quote_sim.access import PermissionDenied
from quote_sim.approval import InvalidTransition
from quote_sim.audit import AuditLog
from quote_sim.evidence import PriceList
from quote_sim.models import QuoteState
from quote_sim.pricing import MAX_QUANTITY, ValidationError
from quote_sim.service import QuoteDesk

from conftest import TEST_APPROVAL_POLICY, TEST_RULE_ID

ABOVE_AUTO_APPROVE = Decimal("0.20")
NO_DISCOUNT = Decimal("0")


def draft_with_widget(
    desk: QuoteDesk,
    *,
    discount: Decimal = ABOVE_AUTO_APPROVE,
    price_list_version: str | None = "test-v1",
) -> str:
    quote = desk.create_quote("agent-1")
    desk.add_line(
        "agent-1",
        quote.quote_id,
        product_id="widget",
        quantity=2,
        discount=discount,
        discount_rule_id=TEST_RULE_ID,
        price_list_version=price_list_version,
    )
    return quote.quote_id


def test_agent_creates_draft_with_sequential_quote_id(desk: QuoteDesk) -> None:
    first = desk.create_quote("agent-1")
    second = desk.create_quote("agent-1")

    assert (first.quote_id, second.quote_id) == ("Q-0001", "Q-0002")
    assert first.state is QuoteState.DRAFT
    assert first.creator_id == "agent-1"


def test_viewer_cannot_create_quote_and_attempt_is_logged(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    with pytest.raises(PermissionDenied):
        desk.create_quote("viewer-1")

    entry = audit_log.entries[-1]
    assert (entry.actor_id, entry.role, entry.action) == ("viewer-1", "viewer", "create_quote")
    assert entry.details["result"] == "denied"
    assert desk.quote_ids == ()


def test_unknown_actor_is_denied_and_logged_with_unknown_role(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    quote_id = draft_with_widget(desk)

    with pytest.raises(PermissionDenied, match="unknown user"):
        desk.submit("intruder-1", quote_id)

    entry = audit_log.entries[-1]
    assert (entry.actor_id, entry.role, entry.action) == ("intruder-1", "unknown", "submit_quote")
    assert entry.details["result"] == "denied"


def test_added_line_records_version_snapshot_and_rule(desk: QuoteDesk) -> None:
    quote_id = draft_with_widget(desk, price_list_version="test-v1")

    line = desk.add_line(
        "sales-1",
        quote_id,
        product_id="cable",
        quantity=3,
        discount=Decimal("0"),
        discount_rule_id=TEST_RULE_ID,
        price_list_version="test-v1",
    ).line_items[-1]

    assert line.evidence is not None
    assert line.evidence.price_list_version == "test-v1"
    assert line.evidence.unit_price_snapshot == Decimal("2.00")
    assert line.evidence.discount_rule_id == TEST_RULE_ID


def test_add_line_without_version_uses_latest_published_price_list(desk: QuoteDesk) -> None:
    quote_id = draft_with_widget(desk, price_list_version=None)

    line = desk.view("sales-1", quote_id).lines[0]

    assert line.price_list_version == "test-v2"
    assert line.unit_price == Decimal("12.00")


def test_invalid_quantity_is_rejected_and_logged(desk: QuoteDesk, audit_log: AuditLog) -> None:
    quote = desk.create_quote("agent-1")

    with pytest.raises(ValidationError, match="positive integer"):
        desk.add_line(
            "agent-1",
            quote.quote_id,
            product_id="widget",
            quantity=0,
            discount=Decimal("0"),
            discount_rule_id=TEST_RULE_ID,
        )

    entry = audit_log.entries[-1]
    assert entry.action == "edit_draft"
    assert entry.details["result"] == "failed"
    assert entry.to_state is None


def test_quantity_at_maximum_is_accepted_and_one_more_is_rejected_and_logged(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    quote_id = desk.create_quote("sales-1").quote_id

    def add_widgets(quantity: int) -> None:
        desk.add_line(
            "sales-1",
            quote_id,
            product_id="widget",
            quantity=quantity,
            discount=NO_DISCOUNT,
            discount_rule_id=TEST_RULE_ID,
        )

    add_widgets(MAX_QUANTITY)
    with pytest.raises(ValidationError, match="at most 999999"):
        add_widgets(MAX_QUANTITY + 1)

    assert [line.quantity for line in desk.view("sales-1", quote_id).lines] == [MAX_QUANTITY]
    assert audit_log.entries[-2].details["result"] == "failed"


def test_update_line_keeps_original_price_list_version(desk: QuoteDesk) -> None:
    quote_id = draft_with_widget(desk, price_list_version="test-v1")
    desk.price_lists.publish(PriceList("test-v3", {"widget": Decimal("50.00")}))

    updated = desk.update_line(
        "sales-1",
        quote_id,
        0,
        quantity=5,
        discount=Decimal("0.05"),
        discount_rule_id=TEST_RULE_ID,
    )

    line = updated.line_items[0]
    assert line.quantity == 5
    assert line.unit_price == Decimal("10.00")
    assert line.evidence is not None
    assert line.evidence.price_list_version == "test-v1"


def test_removing_line_at_missing_index_is_rejected(desk: QuoteDesk) -> None:
    quote_id = draft_with_widget(desk)

    with pytest.raises(ValidationError, match="no line at index 1"):
        desk.remove_line("agent-1", quote_id, 1)


def test_manager_cannot_edit_draft(desk: QuoteDesk) -> None:
    quote_id = draft_with_widget(desk)

    with pytest.raises(PermissionDenied):
        desk.remove_line("manager-1", quote_id, 0)


def test_editing_pending_quote_raises_invalid_transition_and_is_logged(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    quote_id = draft_with_widget(desk)
    desk.submit("sales-1", quote_id)

    with pytest.raises(InvalidTransition, match="cannot edit a quote that is pending approval"):
        desk.remove_line("sales-1", quote_id, 0)

    entry = audit_log.entries[-1]
    assert entry.from_state is QuoteState.PENDING_APPROVAL
    assert entry.details["result"] == "failed"


def test_editing_sent_quote_is_rejected(desk: QuoteDesk) -> None:
    quote_id = draft_with_widget(desk)
    desk.submit("sales-1", quote_id)
    desk.approve("manager-1", quote_id)
    desk.send("sales-1", quote_id)

    with pytest.raises(InvalidTransition, match="sent"):
        desk.remove_line("sales-1", quote_id, 0)


def manager_approved_quote(desk: QuoteDesk) -> str:
    """One line of 2 widgets from test-v1, submitted by sales-1 and approved by manager-1."""
    quote_id = draft_with_widget(desk, price_list_version="test-v1")
    desk.submit("sales-1", quote_id)
    desk.approve("manager-1", quote_id)
    return quote_id


def test_editing_approved_quote_returns_it_to_draft_and_clears_approval(desk: QuoteDesk) -> None:
    # Question 2 (docs/PROJECT.md), owner decision. The approval covered the old lines only.
    quote_id = manager_approved_quote(desk)

    edited = desk.remove_line("sales-2", quote_id, 0)

    assert edited.state is QuoteState.DRAFT
    assert (edited.submitted_by, edited.approved_by) == (None, None)


def test_agent_cannot_edit_approved_quote_and_approval_stays(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    quote_id = manager_approved_quote(desk)

    with pytest.raises(PermissionDenied, match="agent cannot perform edit_approved"):
        desk.remove_line("agent-1", quote_id, 0)

    assert audit_log.entries[-1].details["result"] == "denied"
    view = desk.view("sales-1", quote_id)
    assert (view.state, view.approved_by) == (QuoteState.APPROVED, "manager-1")


def test_editing_approved_line_keeps_its_original_price_list(desk: QuoteDesk) -> None:
    quote_id = manager_approved_quote(desk)

    edited = desk.update_line(
        "sales-1", quote_id, 0, quantity=5, discount=NO_DISCOUNT, discount_rule_id=TEST_RULE_ID
    )

    line = edited.line_items[0]
    assert (line.quantity, line.unit_price) == (5, Decimal("10.00"))
    assert line.evidence is not None
    assert line.evidence.price_list_version == "test-v1"


def test_audit_says_what_was_changed_on_approved_quote(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    quote_id = manager_approved_quote(desk)

    desk.update_line(
        "sales-1", quote_id, 0, quantity=5, discount=NO_DISCOUNT, discount_rule_id=TEST_RULE_ID
    )

    entry = audit_log.entries[-1]
    assert (entry.action, entry.to_state) == ("edit_approved", QuoteState.DRAFT)
    assert entry.details["change"] == "update_line"
    assert (entry.details["line_index"], entry.details["quantity"]) == (0, 5)


def test_audit_of_added_line_says_discount_price_list_and_rule(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    draft_with_widget(desk, discount=Decimal("0.125"), price_list_version="test-v1")

    assert audit_log.entries[-1].details == {
        "change": "add_line",
        "product_id": "widget",
        "quantity": 2,
        "discount": "12.5%",
        "price_list_version": "test-v1",
        "discount_rule_id": TEST_RULE_ID,
    }


def test_audit_of_updated_line_says_old_and_new_values(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    quote_id = draft_with_widget(desk, discount=NO_DISCOUNT)

    desk.update_line(
        "sales-1", quote_id, 0, quantity=5, discount=Decimal("0.25"), discount_rule_id=TEST_RULE_ID
    )

    assert audit_log.entries[-1].details == {
        "change": "update_line",
        "line_index": 0,
        "product_id": "widget",
        "quantity": 5,
        "previous_quantity": 2,
        "discount": "25%",
        "previous_discount": "0%",
    }


def test_audit_of_removed_line_says_what_was_removed(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    quote_id = draft_with_widget(desk, discount=Decimal("0.20"))

    desk.remove_line("sales-1", quote_id, 0)

    # The line is gone from the quote, so the log is the only place left that describes it.
    assert audit_log.entries[-1].details == {
        "change": "remove_line",
        "line_index": 0,
        "product_id": "widget",
        "quantity": 2,
        "discount": "20%",
    }


def test_failed_edit_of_approved_quote_is_logged_as_edit_approved(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    quote_id = manager_approved_quote(desk)

    with pytest.raises(ValidationError, match="no line at index 9"):
        desk.remove_line("sales-1", quote_id, 9)

    entry = audit_log.entries[-1]
    assert (entry.action, entry.details["result"]) == ("edit_approved", "failed")
    assert desk.view("sales-1", quote_id).state is QuoteState.APPROVED


def test_rejection_reason_is_audited_and_visible_to_sales(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    quote_id = draft_with_widget(desk)
    desk.submit("sales-1", quote_id)

    desk.reject("manager-1", quote_id, "Discount is too high")

    assert audit_log.entries[-1].details["rejection_reason"] == "Discount is too high"
    assert desk.view("sales-1", quote_id).rejection_reason == "Discount is too high"


def test_rejection_reason_stays_while_reworking_and_clears_on_resubmission(
    desk: QuoteDesk,
) -> None:
    quote_id = draft_with_widget(desk)
    desk.submit("sales-1", quote_id)
    desk.reject("manager-1", quote_id, "Discount is too high")

    revised = desk.revise("sales-1", quote_id)
    resubmitted = desk.submit("sales-1", quote_id)

    assert revised.rejection_reason == "Discount is too high"
    assert resubmitted.rejection_reason is None


def test_rejected_quote_can_be_reworked_and_approved(desk: QuoteDesk) -> None:
    quote_id = draft_with_widget(desk)
    desk.submit("sales-1", quote_id)
    desk.reject("manager-1", quote_id, "Please add a cable")

    desk.revise("sales-1", quote_id)
    desk.add_line(
        "sales-1",
        quote_id,
        product_id="cable",
        quantity=1,
        discount=NO_DISCOUNT,
        discount_rule_id=TEST_RULE_ID,
    )
    desk.submit("sales-1", quote_id)
    approved = desk.approve("manager-1", quote_id)

    assert approved.state is QuoteState.APPROVED
    assert len(approved.line_items) == 2


def test_failed_approval_writes_exactly_one_audit_entry(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    quote_id = draft_with_widget(desk)
    desk.submit("sales-1", quote_id)
    entries_before = len(audit_log.entries)

    with pytest.raises(PermissionDenied):
        desk.approve("sales-1", quote_id)

    assert len(audit_log.entries) == entries_before + 1


def test_unknown_quote_id_is_rejected_and_logged(desk: QuoteDesk, audit_log: AuditLog) -> None:
    with pytest.raises(ValidationError, match="unknown quote"):
        desk.submit("sales-1", "Q-9999")

    entry = audit_log.entries[-1]
    assert (entry.quote_id, entry.action) == ("Q-9999", "submit_quote")
    assert entry.details["result"] == "failed"


def test_viewing_quote_is_audited_with_cost_visibility(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    quote_id = draft_with_widget(desk)

    desk.view("manager-1", quote_id)
    desk.view("viewer-1", quote_id)

    manager_entry, viewer_entry = audit_log.entries[-2:]
    assert manager_entry.action == viewer_entry.action == "view_quote"
    assert manager_entry.details["cost_margin_visible"] is True
    assert viewer_entry.details["cost_margin_visible"] is False


def test_agent_draft_to_sent_flow_records_every_step(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    quote_id = draft_with_widget(desk)
    desk.submit("sales-1", quote_id)
    desk.approve("manager-1", quote_id)
    sent = desk.send("sales-1", quote_id)

    assert sent.state is QuoteState.SENT
    assert [(entry.actor_id, entry.action) for entry in audit_log.entries] == [
        ("agent-1", "create_quote"),
        ("agent-1", "edit_draft"),
        ("sales-1", "submit_quote"),
        ("manager-1", "approve_quote"),
        ("sales-1", "send_quote"),
    ]


def test_old_price_list_needs_manager_even_without_discount(desk: QuoteDesk) -> None:
    quote_id = draft_with_widget(desk, discount=NO_DISCOUNT, price_list_version="test-v1")

    submitted = desk.submit("sales-1", quote_id)

    assert submitted.state is QuoteState.PENDING_APPROVAL


def test_one_old_price_line_makes_whole_quote_need_manager(desk: QuoteDesk) -> None:
    quote_id = draft_with_widget(desk, discount=NO_DISCOUNT, price_list_version=None)
    desk.add_line(
        "sales-1",
        quote_id,
        product_id="cable",
        quantity=1,
        discount=NO_DISCOUNT,
        discount_rule_id=TEST_RULE_ID,
        price_list_version="test-v1",
    )

    submitted = desk.submit("sales-1", quote_id)

    assert submitted.state is QuoteState.PENDING_APPROVAL


def test_price_list_published_before_submission_makes_draft_need_manager(
    desk: QuoteDesk,
) -> None:
    quote_id = draft_with_widget(desk, discount=NO_DISCOUNT, price_list_version=None)
    desk.price_lists.publish(PriceList("test-v3", {"widget": Decimal("12.00")}))

    submitted = desk.submit("sales-1", quote_id)

    assert submitted.state is QuoteState.PENDING_APPROVAL


def auto_approved_quote(desk: QuoteDesk) -> str:
    """Submitted by sales-1 and approved by the policy: at the threshold, on the newest prices."""
    quote_id = draft_with_widget(
        desk,
        discount=TEST_APPROVAL_POLICY.auto_approve_threshold,
        price_list_version=None,
    )
    assert desk.submit("sales-1", quote_id).approved_by == "policy"
    return quote_id


def test_submitter_cannot_send_policy_approved_quote_and_attempt_is_logged(
    desk: QuoteDesk, audit_log: AuditLog
) -> None:
    # Question 4 (docs/PROJECT.md), owner decision: without this rule one SALES user could take a
    # quote from submission to the customer with no second person involved.
    quote_id = auto_approved_quote(desk)

    with pytest.raises(PermissionDenied, match="another sales user must send it"):
        desk.send("sales-1", quote_id)

    last = audit_log.entries[-1]
    assert (last.actor_id, last.action, last.to_state) == ("sales-1", "send_quote", None)
    assert last.details["result"] == "denied"
    assert desk.view("sales-1", quote_id).state is QuoteState.APPROVED


def test_another_sales_user_can_send_policy_approved_quote(desk: QuoteDesk) -> None:
    quote_id = auto_approved_quote(desk)

    assert desk.send("sales-2", quote_id).state is QuoteState.SENT
