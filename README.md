# quote-sim

[![tests](https://github.com/thanhtq2701-alt/quote-sim/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/thanhtq2701-alt/quote-sim/actions/workflows/tests.yml)
![Python 3.11–3.14](https://img.shields.io/badge/python-3.11%E2%80%933.14-3776AB?logo=python&logoColor=white)
![Dependencies: standard library + pytest](https://img.shields.io/badge/dependencies-stdlib%20%2B%20pytest-informational)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Live demo](https://img.shields.io/badge/live%20demo-onrender.com-46E3B7?logo=render&logoColor=white)](https://quote-sim.onrender.com)

quote-sim is a small web page and Python program about sales quotes. A simulated agent drafts a price
quote, people or a written rule approve it, and a log records who did what. It is a personal project
for exploring how people can stay in control when an AI assistant prepares price quotes, not a
product. The data is fake, and the agent follows fixed rules: there is no real AI model in it.

AI assistants wrote most of the code; [AI assistance](#ai-assistance) says who did what.

**Try it in a minute:** https://quote-sim.onrender.com (the first load can take about a minute,
because the free server sleeps)

1. Under **Try a scenario**, press **Blocked shortcuts**. The audit log shows two denied attempts in
   red (on a phone, scroll down to it and swipe the table left to see why).
2. Under **Acting as**, at the top of the page, choose **Manager M1**. The same quote now also shows
   its cost and margin (on a phone, scroll down to the quote and swipe its table left).
3. Under **Ask the agent** (on a phone, scroll back up), type `5 widgets with a 0.3 discount` and
   press **Draft quote**. It asks whether you mean 30% or 0.3%.

![The page after step 2: a rejected quote with cost and margin, and an audit log with two denied attempts in red](docs/screenshot.png)

**At a glance**

- **Humans stay in control:** the simulated agent can only create and edit drafts; sales submits
  and sends; a manager approves or rejects, and cannot create or submit quotes. As a second
  safeguard, the code also refuses a manager's decision on a quote they created or submitted.
- **Never one person alone:** when the policy approves a quote instead of a manager, someone other
  than the submitter must send it.
- **Every price has evidence:** each line keeps its price-list version, unit-price snapshot, and
  discount rule, and a quote without valid evidence cannot be submitted. The unit price is checked
  against the price list; the name of the discount rule is only recorded.
- **Policy, not guesswork:** low discounts on current prices are approved by a named policy rule;
  anything above the threshold, or priced from an older price list, waits for a manager.
- **Every attempt on a quote is logged:** the log is append-only and includes denied attempts. When
  a request or a discount is unclear, the program asks first, and nothing is logged.
- **Cost is need-to-know:** only managers see cost and margin.

**Worth a look**

- `0.3` could mean 0.3% or 30%, so the program asks instead of guessing:
  [quote_sim/interpret.py](quote_sim/interpret.py).
- An older price list hid a discount of about 17% in the sample data. Such quotes now need a manager:
  [docs/PROJECT.md](docs/PROJECT.md), question 10.
- Denied attempts are logged as well as successful ones:
  [quote_sim/service.py](quote_sim/service.py).

## Problem

Sales quotes can be difficult to review when pricing evidence, permissions, and approval history
are kept in separate places. This learning project models a small quote workflow where line prices
retain their source evidence, roles have different permissions, and approval decisions are audited.
All data is fake; the simulated agent is rule-based and does not call an LLM or an external service.

## Workflow

The current draft workflow map is in [docs/workflow.md](docs/workflow.md) and is pending engineer
review; until then, open points use interim decisions listed at the end of that file. The repository layout, architecture, module map, and open questions are in
[docs/PROJECT.md](docs/PROJECT.md).

## Design decisions

- Python 3.11 or newer; the current development machine has Python 3.14.10.
- The standard library is used for application code; pytest is the only project dependency.
- Currency is USD with two decimal places. Each line and the VAT amount use `ROUND_HALF_UP`; VAT
  is calculated from the sum of rounded line totals.
- Discounts are decimal fractions (for example, `0.10` means 10%); each line keeps its catalog
  unit-price snapshot.
- Discount limit and VAT rate are required `PricingPolicy` values. No application values have been
  chosen; tests use named values only to verify calculations.
- Permissions are a role-to-action matrix. Quote-specific separation of duties is checked with
  quote context in the approval phase.
- Auto-approval threshold and rule id are required `ApprovalPolicy` values. No application values
  have been chosen; tests use named values only to verify the boundary behavior.
- Audit entries use an injectable timezone-aware UTC clock. Sales may rework a
  rejected or an approved quote; it returns to draft and must be submitted and approved again.
  A rejection needs a reason, which stays on the quote until it is submitted again.
- Price lists are versioned fake JSON files with Decimal prices; each quote line keeps its source
  version, unit-price snapshot, and explicit discount-rule id. Submission requires valid evidence.
- The demo's named pricing and approval values are illustrative scenario inputs, not application
  defaults.
- Every action goes through `QuoteDesk`, which looks the actor's role up in the fake user
  directory (callers cannot claim a role) and audits creates, edits, and reads as well as
  workflow transitions. Margin is visible only to MANAGER and is rounded to cents like other
  money values.
- The simulated agent is rule-based. It understands plain-English requests (quantities as digits
  or words, short product names, plurals, one discount, a price-list version) and asks instead of
  guessing whenever something is unclear; a misunderstood request creates nothing. A discount at
  either end of the request covers every product; between two products, the agent asks.
- Discount input: `10%` or `10 percent` is a percentage; a number above 1 can only be a
  percentage; `0` is zero; a number from 0 to 1 (such as `0.3`) is ambiguous, so the person is
  asked whether they meant 0.3% or 30%. At most 20 characters and 4 decimal places, without
  scientific notation.
- A line can have a quantity of at most 999,999. This is a technical limit that keeps totals exact,
  not a business rule.
- The `main` branch is protected by a GitHub ruleset: it cannot be deleted or force-pushed, and
  every change arrives through a pull request whose CI checks pass on Python 3.11–3.14.
- `.gitattributes` stores and checks out every text file with LF line endings, so Windows and
  Linux (CI) see identical files whatever each machine's `core.autocrlf` setting is.
- The browser demo is hosted on Render from `render.yaml`, so its settings are reviewed in pull
  requests. It deploys only after CI passes on `main`, runs Python 3.14.10 (CI tests the 3.14
  series), and its build runs the fake-data check instead of installing anything.
- The web server serves only a fixed list of files, limits requests to 64 KiB and 200 steps,
  answers malformed JSON (including deeply nested JSON) with HTTP 400, closes connections that stay
  idle for 10 seconds or last longer than 30 seconds in total, and sends a strict
  Content-Security-Policy and an HSTS header.

## How to run

In PowerShell:

```powershell
git clone https://github.com/thanhtq2701-alt/quote-sim.git
cd quote-sim
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m tools.check_data
python -m pytest
```

If PowerShell refuses to run `Activate.ps1`, run `Set-ExecutionPolicy -Scope Process RemoteSigned`
first; it only affects the current window. On macOS or Linux, replace the two `.venv` lines with
`python3 -m venv .venv` and `source .venv/bin/activate`.

`tools.check_data` checks the fake files in `data/` (every price list is listed in
`quote_sim/config.py` and named after its version, every role has a user, every product sold in
the newest price list has a cost). GitHub Actions runs the last two commands on Python 3.11, 3.12,
3.13, and 3.14 for every push and pull request.

The virtual environment is local and excluded from Git. Use a Python 3.11+ launcher version in
place of `3.14` if needed.

Run the scripted demo from the project root:

```powershell
python -m quote_sim.demo
```

The agent drafts a quote from a plain-English request; sales submits it; a sales attempt to approve
it is denied; a manager approves it; the same quote is shown to a manager (with margin) and a
viewer (without); sales sends it. The audit log printed at the end is the one the desk wrote.

Run the browser demo locally:

```powershell
python -m server
```

Open `http://localhost:8000`. Pick who you are acting as, ask the rule-based agent to draft a
quote, then submit, approve, reject, or send it as different users. Quotes are shown from the
acting user's point of view (only managers see cost and margin), and the audit log lists every
attempt, including denied ones. Nothing is saved: the browser keeps the list of steps and the
server replays them on a fresh in-memory desk for every click. The log is rebuilt each time too, so
its read entries show only the user you are acting as now. The same demo runs publicly at
https://quote-sim.onrender.com; see [docs/deployment.md](docs/deployment.md) for how it is hosted.

## Test results

Verified with `python -m pytest -q`: 225 tests passed.

- `tests/test_access.py` — 20 tests.
- `tests/test_agent.py` — 38 tests.
- `tests/test_approval.py` — 27 tests.
- `tests/test_check_data.py` — 7 tests.
- `tests/test_demo.py` — 4 tests.
- `tests/test_evidence.py` — 16 tests.
- `tests/test_interpret.py` — 12 tests.
- `tests/test_pricing.py` — 14 tests.
- `tests/test_server.py` — 42 tests.
- `tests/test_service.py` — 32 tests.
- `tests/test_users.py` — 5 tests.
- `tests/test_views.py` — 8 tests.

Counts include parametrized cases (one test function run with several inputs counts once per
input).

## Limitations

This is a small rule-based simulator using fake data, without persistent storage or real quote
delivery. The standard-library web server is an educational demo, not a production-hardened service;
it has no accounts and must not receive real customer or pricing data. The public demo runs on
Render's free plan, so it sleeps after 15 idle minutes and may be restarted at any time. The workflow is a draft and
is subject to engineer review. Who may revise, edit, and
send a quote are decisions by the project owner while the engineer review is pending; see the open
questions in [docs/PROJECT.md](docs/PROJECT.md).

## AI assistance

Most of the code, tests, and documentation was written by AI assistants and directed by the project
owner. GitHub Copilot co-authored the first version and wrote PR [#18](https://github.com/thanhtq2701-alt/quote-sim/pull/18).
Claude wrote most of the rest, including this section. Only some commits carry an AI co-author line;
this section applies to all of them.

**What the project owner did**

- Started the project and wrote its brief ([CLAUDE.md](CLAUDE.md)) with AI help: the problem, the
  roles, the quote states, and the approval and evidence rules.
- Set the limits: standard library and pytest only, `Decimal` for money, fake data only, no real
  LLM, and no running cost.
- Decided who may revise a rejected quote and edit an approved one ([#14](https://github.com/thanhtq2701-alt/quote-sim/pull/14)).
- Decided that a rule-approved quote needs a second person to send it ([#12](https://github.com/thanhtq2701-alt/quote-sim/pull/12)),
  and that old price lists need a manager ([#11](https://github.com/thanhtq2701-alt/quote-sim/pull/11)).
- Decided that a rejection needs a reason ([#15](https://github.com/thanhtq2701-alt/quote-sim/pull/15)).
- Kept the nine workflow questions open for an engineer instead of calling them settled
  ([#3](https://github.com/thanhtq2701-alt/quote-sim/pull/3)).
- Protected the `main` branch, so every change needs a pull request and passing checks
  ([#4](https://github.com/thanhtq2701-alt/quote-sim/pull/4)).
- Put the site online on Render and checked it in a browser ([#5](https://github.com/thanhtq2701-alt/quote-sim/pull/5), [#6](https://github.com/thanhtq2701-alt/quote-sim/pull/6)).
- Decided that the page scrolls to the result of every action ([#26](https://github.com/thanhtq2701-alt/quote-sim/pull/26)).
- Approved a written plan, and the list of new tests where there were any, before the AI changed
  the code.
- Ran the Git commands and merged every pull request.

The plans and approvals, the decision in #26, and Copilot's part in #18 are the owner's account; the
repository itself does not record them.

**What the AI did**

- Wrote the code, tests, and documentation, and explained them.
- Found problems and suggested fixes, such as an old price list that worked like a hidden discount.
- Checked its own work, for example by confirming that new tests fail on the old code.

**What this does not prove**

Passing tests show that the code does what the tests say, not that the business rules are right. No
engineer has reviewed the workflow yet, and the sample values are not real business rules.

---

Part of [Thanh's City](https://thanhcity.onrender.com/#khu-lam-viec), a 3D city that links to my
other sites (in Vietnamese).
