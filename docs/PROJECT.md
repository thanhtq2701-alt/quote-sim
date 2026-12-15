# quote-sim — project overview

A learning project that simulates an AI-agent-assisted sales-quote workflow. A rule-based
"agent" drafts quotes from plain-English requests; humans control access and approval; every
price on a quote points at the versioned price list it came from; every attempt, including
denied ones, is written to an append-only audit log. All data is fake, and no LLM or external
API is called.

## Repository layout

```
.github/workflows/  CI: data check + pytest on Python 3.11–3.14
data/               fake price lists (v1–v3), users, internal cost sheet
docs/               this overview, the workflow map, deployment notes
quote_sim/          the domain library (no web code)
server/             standard-library HTTP server: JSON API + static files
tests/              pytest suite, one file per module
tools/              maintenance scripts (python -m tools.check_data)
web/                the browser page: index.html, app.js, styles.css (no build step)
CHANGELOG.md        what changed, by day, with links to pull requests
CLAUDE.md           the project brief and phase plan used with the AI assistant
README.md           problem, decisions, how to run, test results
```

## Architecture

Dependencies only point downwards: `web` knows nothing about Python, `server` translates HTTP
to library calls, and `quote_sim` knows nothing about HTTP.

```mermaid
flowchart TD
    Web["web/ (browser)<br/>keeps the list of steps, draws results"] -->|"POST /api/replay"| Server
    Server["server/<br/>validates JSON, replays steps on a fresh desk"] --> Desk
    Server --> Agent
    Agent["agent.py<br/>plain English → items, discount, version"] --> Desk
    Desk["service.py — QuoteDesk<br/>resolves actor → role, audits every attempt"] --> Workflow
    Desk --> Views["views.py<br/>role-shaped read models (cost for MANAGER only)"]
    Workflow["approval.py<br/>transition table, auto-approval, separation of duties"] --> Access["access.py<br/>role → action matrix"]
    Workflow --> Evidence["evidence.py<br/>versioned price lists, line evidence"]
    Desk --> Pricing["pricing.py<br/>Decimal money, rounding, VAT"]
    Desk --> Audit["audit.py<br/>append-only log, injectable clock"]
```

### What happens on one click

1. The browser appends a step, for example `{"action": "approve", "actor": "manager-01",
   "quote_id": "Q-0001"}`, to its list and sends the whole list.
2. The server builds a new, empty `QuoteDesk` and replays every step in order. A refused step
   (wrong role, wrong state) is recorded in the audit log and the replay continues.
3. Quotes are read back through `QuoteDesk.view()` as the chosen user, so a VIEWER never receives
   cost or margin, and those reads are audited too.
4. If a step cannot be understood (an unknown product, or a discount such as `0.3` that could
   mean 0.3% or 30%), the server answers HTTP 422 with a question. Nothing is kept or audited
   until the person answers.

Because nothing is stored on the server, visitors cannot see each other's quotes, and the same
steps always produce the same audit log.

## Module map

| Module | Responsibility |
|---|---|
| `quote_sim/models.py` | Frozen dataclasses: `Quote`, `LineItem`, `LineEvidence`, policies, `QuoteState` |
| `quote_sim/pricing.py` | Line totals, subtotal, VAT; USD cents with `ROUND_HALF_UP`; input validation |
| `quote_sim/access.py` | Permission matrix as data; `check_permission`, `is_allowed` |
| `quote_sim/approval.py` | Explicit transition table; auto-approval policy; manager decisions |
| `quote_sim/evidence.py` | Loading and publishing price-list versions; attaching and validating evidence |
| `quote_sim/audit.py` | Append-only audit log with frozen entries and an injectable clock |
| `quote_sim/users.py` | Fake user directory; unknown actors are denied |
| `quote_sim/costs.py` | Internal cost sheet, kept apart from price lists |
| `quote_sim/views.py` | Read models shaped per role; the one place cost/margin visibility is decided |
| `quote_sim/service.py` | `QuoteDesk`: the single entry point for every action |
| `quote_sim/interpret.py` | Reading typed discounts; asking when a value is ambiguous |
| `quote_sim/agent.py` | Rule-based drafting agent: parse, match products, choose and explain discounts |
| `quote_sim/config.py` | Illustrative demo values and data paths (not business rules) |
| `quote_sim/demo_data.py` | Builds the demo desk and agent from `config.py` for both demos |
| `quote_sim/demo.py` | Terminal demo: `python -m quote_sim.demo` |
| `server/scenario.py` | Step validation and stateless replay |
| `server/serialize.py` | JSON shapes; money leaves the server as strings |
| `server/app.py` | Routes, request limits, security headers |
| `tools/check_data.py` | Checks `data/` files: versions, users per role, costs for sold products |

## Status

- Phases 0–6 of the original plan are complete.
- Extension steps after the plan:
  1. Users, cost sheet, role-shaped views, `QuoteDesk`, rule-based agent.
  2. Browser simulator (`server/` + `web/`), plain-English agent requests, discount
     clarification.
  3. Repository tidy-up: `tools/check_data.py`, CI, this overview, terminal demo rebuilt on
     `QuoteDesk`.
- Server fix: the request body is read before a request is rejected, so Windows clients get the
  400 answer instead of a connection reset.
- Interim decisions on the open questions recorded (2026-11-15); engineer review still pending.
- Test counts per file are listed in the [README](../README.md#test-results).

## Open questions (pending engineer review)

These are deliberately undecided. The code denies or flags them rather than guessing.

**Interim decision (2026-11-15):** the engineer was not available, so the project owner kept the
current behaviour described after each question. These are interim decisions, not engineer
answers: the questions stay open, and an answer will be recorded in CLAUDE.md under "Changes
after engineer review". Where a test pins the current behaviour, it is named, so changing the
behaviour later makes that test fail on purpose. Questions the owner has decided since then are
marked *Owner decision*; they are still waiting for the engineer review too.

**Authority and workflow**

1. **Who may revise a rejected quote (REJECTED → DRAFT)?** *Owner decision (2026-12-14), not an
   engineer answer:* any SALES user, as for any other draft. AGENT and MANAGER are denied. A
   rejection needs a reason, so sales know what to fix. A revised quote whose discounts are now
   within the threshold can be approved by the policy without going back to the manager. Pinned by
   `test_any_sales_user_can_revise_rejected_quote_and_submitter_is_cleared` and
   `test_other_roles_cannot_revise_rejected_quote_and_attempt_is_logged`.
2. **Who may edit an approved quote (it returns to DRAFT and loses its approval), and which price
   list do edited lines use: the line's original version or the newest one?** *Owner decision
   (2026-12-14), not an engineer answer:* any SALES user. Lines already on the quote keep their
   original version; a new line uses the newest one unless another is chosen, as in any draft.
   Pinned by `test_editing_approved_quote_returns_it_to_draft_and_clears_approval`,
   `test_agent_cannot_edit_approved_quote_and_approval_stays`, and
   `test_editing_approved_line_keeps_its_original_price_list`.
3. **Who may publish a new price-list version?** Today it is a file added to `data/` and listed in
   `config.py`; there is no publishing role.
4. **May the person who submitted a quote also send it, or should sending be separated like
   approval?** *Owner decision (2026-12-14), not an engineer answer:* when the policy approved the
   quote, someone other than the submitter must send it, so every sent quote involves at least two
   people. After a manager's approval the submitter may still send. Pinned by
   `test_submitter_cannot_send_policy_approved_quote_and_attempt_is_logged` and
   `test_another_sales_user_can_send_policy_approved_quote`.

**Policy**

5. **Should a customer-requested discount replace the volume rule?** The agent currently uses the
   customer's figure as stated (within the maximum) and writes the volume-rule figure in its note
   for the approver. Pinned by `test_requested_discount_overrides_volume_rule_and_is_explained`.
6. **What are the real values for the maximum line discount, the auto-approval threshold, and the
   VAT rate?** The demos use illustrative values from `config.py` (30%, 10%, 10%); the library
   requires them as parameters and has no defaults.

**Audit**

7. **Should reading a quote be audited?** It is, including whether cost and margin were visible.
   Pinned by `test_viewing_quote_is_audited_with_cost_visibility`.
8. **Should a request the agent could not understand be audited?** It is not: nothing was
   attempted on a quote. The browser shows the question instead. Pinned by
   `test_unknown_product_fails_before_any_quote_is_created` and
   `test_requested_discount_above_maximum_is_asked_before_creating_quote`.
9. **Which roles may read the audit log?** The library exposes read-only copies to its caller; in
   the browser demo every role sees the whole log, including the reasons for denials.

**Added later by the project owner**

10. **May a quote use an older price list without a manager?** No. *Owner decision (2026-12-14), not
    an engineer answer:* an older list can be cheaper, which hid a discount of about 17% from the
    10% threshold. Older lists stay usable, but any such line sends the quote to a MANAGER, also
    when a newer list is published before submission. Pinned by
    `test_old_price_list_needs_manager_even_without_discount` and
    `test_price_list_published_before_submission_makes_draft_need_manager`.

## Thanh's City

quote-sim is the building **Khu làm việc** (code `khu-lam-viec`) in
[Thanh's City](https://thanhcity.onrender.com/#khu-lam-viec), a 3D city that links to separate
sites. The city only points the way: there is no shared login, database or tracking.

- **Signpost:** a `<nav class="city-sign">` in the footer of `web/index.html` links to the
  building and to the four other products. It holds the only copy of the product list; replace it
  with the city's shared list once one exists (there is none yet). Two tests in
  `tests/test_server.py` pin the building link and the rule that links to other sites open in a
  new tab with `rel="noopener"`.
- **Names and addresses are agreed with the city.** The city shows this project as "Quote Sim"
  with the line "Mô phỏng báo giá". Renaming it, moving it to another address, changing its scope
  or that line, or changing the other products' names or addresses is agreed with the city owner
  first; neither side changes alone.
- **CHANGELOG for the city bulletin:** the weekly city bulletin is written from `CHANGELOG.md`.
  Every pull request that changes something users can see adds one line: one change per line,
  written for users and short enough to copy, dated by the day it reached `main`. Only what was
  merged; no user counts or effects that were not measured. A pull request that changes nothing
  users can see needs no line. This repository does not write the bulletin and does not edit the
  city's repository.

### Direction of quote-sim

- Running, but low priority: only bug fixes and tasks the owner asks for. Larger changes are
  proposed first and wait for approval.
- The open questions above wait for a real engineer review; answers are recorded as `CLAUDE.md`
  describes, never replaced by owner decisions.
- Running cost stays $0 (Render free plan, no payment card). Fake data only.
- No code is split out of quote-sim for reuse elsewhere until a second product really needs the
  same mechanism.
- Work pauses according to Thanh's schedule; during a pause only a broken site gets fixed.

## Limitations

- In-memory only; no accounts; no real quote delivery. The web server is a learning demo, not a
  production service, and must never receive real customer or pricing data.
- The agent understands a small, fixed vocabulary of English phrasing. It asks rather than guesses,
  so unusual wording leads to a question, not a wrong quote.
- Published price-list files are not protected against being edited in place; the rule "a
  published version never changes" is enforced in memory and by review, not by the file system.
- Every role can read a rejection reason, and nothing stops a manager from typing cost or margin
  into it. The browser page only warns against it.
- In the browser demo, removing a line from an approved quote clears its approval at once, without
  asking for confirmation.
- A quote the policy approved needs a second SALES user to send it (question 4), so a team with
  only one could not send small orders.

## Workflow and deployment

- Workflow map and table: [workflow.md](workflow.md) (DRAFT – pending engineer review).
- Hosting the browser demo: [deployment.md](deployment.md).
