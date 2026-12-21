# Quote workflow

**DRAFT – pending engineer review**

This map describes what the code does today. An engineer has not reviewed it yet. Where the brief
left a question open, the project owner has kept the current behaviour as an **interim decision**
(2026-11-15); those points are marked *interim* below and listed at the end. They are not engineer
answers and may change after review.

Every action goes through `QuoteDesk` (`quote_sim/service.py`), which looks up the actor's role in
the fake user directory (unknown actors are denied) and writes every attempt to the audit log.

## Flow

```mermaid
flowchart TD
    Publish["Price-list version added to data/ and listed in config.py; no publishing role (interim)"] --> Available["Version is available for new quote evidence"]
    Available -.-> Immutable["Existing quote price snapshots remain unchanged"]

    Request(["Plain-English request, e.g. 60 x sample-widget"]) --> Understood{"AGENT understands it?"}
    Understood -->|"No: unknown product, vague quantity, ambiguous discount, ..."| Ask["Ask the person; no quote is created and nothing is audited (interim)"]
    Ask --> Request
    Understood -->|Yes| Create["AGENT creates DRAFT (SALES may also create one directly)"]
    Create --> EditDraft["AGENT or SALES adds or edits DRAFT line items"]
    EditDraft --> Evidence["Record product, price-list version, unit-price snapshot, and discount rule"]
    Evidence --> Submit{"SALES submits?"}
    Submit -->|No| EditDraft
    Submit -->|Yes| Check{"Inputs, discounts, and evidence valid?"}
    Check -->|No| Failed["Reject attempt; record failed action in audit log"]
    Failed --> EditDraft
    Check -->|Yes| Threshold{"Every discount <= auto-approval threshold, and every price from the newest price list?"}
    Threshold -->|Yes| Auto["Policy approves; audit actor is policy and rule id is recorded"]
    Threshold -->|No| Pending["PENDING_APPROVAL"]
    Auto --> Approved["APPROVED"]

    Pending --> Decision{"MANAGER is eligible to decide?"}
    Decision -->|"No: created or submitted quote"| Denied["Deny attempt; log it; quote stays pending"]
    Denied --> Pending
    Decision -->|Yes| Review["MANAGER reviews quote"]
    Review --> Outcome{"Approve or reject?"}
    Outcome -->|Approve| Approved
    Outcome -->|"Reject, with a reason"| Rejected["REJECTED"]
    Rejected --> Revise["SALES revises: back to DRAFT"]
    Revise --> EditDraft

    Approved --> Send{"SALES sends? Not the submitter if the policy approved"}
    Send -->|Yes| Sent["SENT (final)"]
    Send -->|No| Approved
    Approved --> EditApproved["SALES edits a line: approval cleared, back to DRAFT"]
    EditApproved --> EditDraft

    Read["Any role reads a quote; cost and margin only for MANAGER"] -.-> Audit["Append-only audit log: every action, including denied and failed attempts and reads"]
    Create -.-> Audit
    EditDraft -.-> Audit
    Submit -.-> Audit
    Auto -.-> Audit
    Review -.-> Audit
    Revise -.-> Audit
    Send -.-> Audit
    EditApproved -.-> Audit
    Failed -.-> Audit
    Denied -.-> Audit
```

## Workflow details

| Step | Actor | Data accessed | Human approval needed? | Evidence recorded | Failure modes |
|---|---|---|---|---|---|
| Publish a price-list version | No role (interim): a file in `data/` listed in `config.py` | Fake product prices and version identifier | Not specified | Versioned price-list file | Invalid price-list data (caught by `python -m tools.check_data`); files are not protected against in-place edits |
| Draft from a plain-English request | AGENT | Request text, product names and aliases, volume discount rules; no cost or margin | No | Agent note per line: why that discount was chosen; a requested discount is used as stated (within the maximum) and the volume-rule figure is noted for the approver (interim) | Request not understood: the person is asked, nothing is created or audited (interim) |
| Create a quote | AGENT or SALES | Quote inputs and available product prices | No | Quote id and initial state | Permission denied; unknown actor |
| Add or edit DRAFT line items | AGENT or SALES | Product, quantity, discount, and price-list version; no cost or margin | No | Product id, price-list version, unit-price snapshot, and discount rule applied; the audit entry says what was added, changed (old and new values), or removed, with the discount | Invalid quantity, unknown product, discount above the maximum, ambiguous discount (asked, not guessed), or invalid transition |
| Submit for approval | SALES | Quote lines, discount limits, and each line's price evidence | No, if policy auto-approves; otherwise MANAGER review follows | Submission attempt and validation result | Permission denied; invalid transition; missing or invalid evidence; discount above the maximum |
| Auto-approve eligible quote | Policy | Validated line discounts, the auto-approval threshold, and the newest price-list version | No | Approval audit entry with actor `policy` and rule id; otherwise the submission entry says why a manager is needed | Quote fails validation, a discount is above the threshold, or a line uses an older price list (owner decision) |
| Review pending quote | MANAGER | Quote and its evidence; cost and margin may be viewed | Yes | Approval or rejection decision in audit log, with the rejection reason | Manager created or submitted the quote; invalid transition; permission denied |
| Revise rejected quote | SALES (owner decision) | Rejected quote | Yes, unless the policy approves the new submission | Revision in audit log; the submitter is cleared | Permission denied; invalid transition |
| Send approved quote | SALES; not the submitter when the policy approved (owner decision) | Approved quote content | Approval has already occurred, by a MANAGER or by policy; after a policy approval a second SALES user must send | Send action in audit log | Permission denied; submitter sends a policy-approved quote; invalid transition |
| Edit an APPROVED quote | SALES (owner decision) | Approved quote and product prices; no cost or margin | Yes, unless the policy approves the new submission | What was changed, and the return to DRAFT; lines already on the quote keep their price-list version | Permission denied; same input checks as a draft edit |
| Read a quote | AGENT, SALES, MANAGER, or VIEWER | Quote fields allowed for the role; cost/margin only for MANAGER | No | Read entry in audit log, including whether cost and margin were visible (interim) | Unknown actor or unknown quote id |
| Read the audit log | Library: whoever holds the desk gets read-only copies. Browser demo: every role sees the whole log (interim) | All audit entries, including reasons for denials | No | None | None; entries cannot be modified or deleted |
| Record an action | System audit facility | Actor id and role, action, quote id, state change, details, and timestamp | No | Append-only audit record; denied and failed attempts are included | Audit write failure must be surfaced; records have no modify/delete API |

## State and role notes

- Allowed state changes are `DRAFT -> PENDING_APPROVAL`, `PENDING_APPROVAL -> APPROVED |
  REJECTED`, `REJECTED -> DRAFT`, and `APPROVED -> SENT`. Any other transition is invalid.
- Any SALES user may revise a `REJECTED` quote or edit an `APPROVED` one (owner decisions). Both
  return it to `DRAFT`, clear the submitter and the approval, and need a new submission. Lines that
  stay keep their original price-list version; AGENT and MANAGER are denied.
- A rejection needs a reason of at most 200 characters (owner decision). Every role can read it; it
  stays on the quote until it is submitted again, and in the audit log for good.
- `SENT` is final: no edits or further transitions.
- AGENT and SALES cannot see cost or margin. VIEWER is read-only and cannot see cost or margin.
- SALES may submit and send, but cannot approve. MANAGER may approve or reject but cannot decide a
  quote they created or submitted.
- Every sent quote involves at least two people: a MANAGER approved it, or the policy approved it
  and someone other than the submitter sent it (owner decision).
- Every action, including denied or failed attempts and reads, is recorded in the append-only
  audit log.
- Existing quote price snapshots do not change when a new price-list version is published. A draft
  that still uses the older prices then needs a MANAGER when it is submitted (owner decision).

## Interim decisions (pending engineer review)

The engineer was not available. On 2026-11-15 the project owner kept the current behaviour for
all nine open questions; questions 1, 2, and 4 have changed since. Each question, the current behaviour, and
the tests that pin it are in [PROJECT.md](PROJECT.md#open-questions-pending-engineer-review).

1. Revise a rejected quote: any SALES user, since 2026-12-14 (owner decision).
2. Edit an approved quote: any SALES user, since 2026-12-14 (owner decision). The approval is
   cleared; lines already on the quote keep their price-list version.
3. Publish a price-list version: no role; a file plus a `config.py` entry.
4. Send: any SALES user. Since 2026-12-14 (owner decision) the submitter may not send a quote the
   policy approved.
5. Customer-requested discount: used as stated (within the maximum); the volume-rule figure is
   noted for the approver.
6. Maximum discount, auto-approval threshold, VAT: illustrative demo values only (30%, 10%, 10%).
7. Reading a quote: audited, with cost/margin visibility.
8. A request the agent did not understand: not audited; the person is asked.
9. Reading the audit log: read-only copies to the caller; every role in the browser demo.

Added later by the project owner, also pending engineer review:

10. Old price lists (2026-12-14): a quote with any line priced from an older list needs a MANAGER.
