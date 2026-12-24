# Changelog

What changed in quote-sim, newest first. There are no numbered releases, so entries are grouped by
the day they reached `main`, under the usual
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) headings. A pull request adds an entry
when it changes something users can see.

## 2026-12-24

### Changed

- The top line and the "Acting as" hint now say exactly what happens: a rule or a manager approves,
  every price has evidence, and the buttons on a quote act as the chosen user. ([#26])
- A note under the audit log says that the log is rebuilt on every click, so its read entries show
  only the user you are acting as. ([#30])
- "Try a scenario" is now right below "Acting as", so a first-time visitor sees it sooner. ([#31])
- On a phone, the page starts with one line about what it does, and the "Blocked shortcuts" scenario
  says that a manager rejects the quote for its discount. ([#33])
- Without a `PORT` setting, `python -m server` accepts connections only from the same computer, not
  from the whole network. ([#33])

### Fixed

- After every action the page scrolls to the result if it is off the screen. Before, tapping "Draft
  quote" on a phone seemed to do nothing. ([#26])
- The example request on the page now works. It asked for cables at v2 prices, but only price list
  v3 has cables. ([#26])
- Two unusual inputs no longer end in a dropped connection: a quantity such as "² widgets" gets a
  question, and a request with half an emoji gets a clear error (HTTP 400). ([#27])
- Three malformed requests get a clear error (HTTP 400) instead of a dropped connection: a number too
  large to store, a length with thousands of digits, and an unreadable address. ([#29])
- An action that a quote's state does not allow is explained in plain words: "cannot approve a quote
  that is rejected" instead of "cannot approve_quote a quote in rejected". ([#30])
- In dark mode, the text on solid blue and red backgrounds, such as "Draft quote", is dark instead of
  white, so it is easier to read. ([#31])
- The tables can be reached and scrolled with the keyboard, and have names for screen readers.
  ([#31])
- The agent asks about a number that starts with a dot. It read ".5% off" as 5%, ten times too much.
  ([#33])
- "A quote for widgets" no longer counts as one widget: the agent asks how many. "A quote for 5
  widgets" is now understood. ([#33])
- A discount of "-0%" is asked about instead of being stored. ([#33])
- A refused request gets its answer even if the rest of it arrives late. ([#34])
- Tools that check a link with a `HEAD` request get the normal answer instead of an error. ([#34])
- A rejection reason needs at least one letter or digit, so an invisible one is refused. ([#34])

### Security

- A request of about 1,000 characters could keep the server busy for up to a second and delay every
  other visitor. It now takes about a hundredth of a second. ([#29])

## 2026-12-22

### Added

- The page asks for confirmation before you add or remove a line on an approved quote, because
  that clears the approval. ([#24])

## 2026-12-21

### Changed

- The audit log now shows who gave which discount. Adding a line records the discount, price list
  and discount rule, and removing one records what was removed. ([#21])

### Fixed

- On a phone, the quotes and the audit log no longer stick out past the edge of the screen. Wide
  tables scroll sideways inside their own box. ([#23])
- The agent asks instead of guessing in three more cases: a discount written between two products
  ("5 widgets at 10% off and 3 cables"), a negative quantity ("-5 widgets"), and two numbers in a
  row ("20-5 widgets", which it used to read as 25). ([#22])
- A failed edit of an approved quote is logged as "edit_approved" instead of "edit_draft". ([#21])
- A line can have a quantity of at most 999,999. Before, an enormous quantity sent straight to the
  server ended in a dropped connection instead of an error message. ([#20])
- An unusable discount such as "1e999999999" now gets a question. Before, the page said the attempt
  was in the audit log when it was not. ([#20])

### Security

- A discount can have at most 20 characters and 4 decimal places. Before, a few characters could
  make the server send back several megabytes. ([#20])

## 2026-12-20

### Added

- The page footer also links to Combina, a new Thanh's City site for playing with
  combinatorics. ([#18])

## 2026-12-15

### Added

- The page footer links to Thanh's City, a 3D city that leads to this simulator and four other
  sites, and to those four sites directly. The links open in a new tab; nothing is tracked or
  saved. ([#16])

## 2026-12-14

### Added

- A manager must say why a quote is rejected. Sales see the reason on the quote while they fix it,
  and the audit log keeps it. ([#15])
- Sales can rework quotes instead of starting over. A rejected quote can be revised, and an approved
  one can be edited; both return to draft and must be submitted and approved again. Prices already
  on the quote stay the same. ([#14])

### Changed

- No quote reaches a customer through one person alone. When the policy approves a quote instead of
  a manager, someone other than the submitter must send it. ([#12])
- A quote with any price from an older price list now waits for a manager, even with no discount.
  Older prices can be lower, so they worked like a hidden discount that nobody reviewed. The audit
  log says why a quote needs a manager. ([#11])

### Fixed

- The browser page no longer shows the word "null" in messages, and the audit log no longer breaks
  apart when the policy approves a quote. ([#13])

### Security

- A connection can last at most 30 seconds in total. Before, a client that kept sending one byte at
  a time could stay connected far longer than the 10-second idle limit suggests. ([#10])

## 2026-12-12

### Changed

- The automated checks run on Node.js 24, which removes a deprecation warning from every run. The
  app itself did not change. ([#8])

## 2026-11-24

### Added

- **The simulator is online** at https://quote-sim.onrender.com, with fake data only. A new version
  goes live only after the automated checks pass. ([#5], [#6])

### Security

- Deeply nested JSON gets a clear error (HTTP 400) instead of a dropped connection. ([#7])
- Connections that stay idle for 10 seconds are closed, now also while the headers are being
  sent. ([#7])
- Browsers are told to use only HTTPS for the site. ([#7])

## 2026-11-18

### Added

- A test that records a known gap: when the policy approves a quote automatically, one salesperson
  can submit and send it with no second person involved. ([#3])

### Changed

- The nine open workflow questions have interim answers from the project owner. They stay open,
  pending an engineer review. ([#3])
- The workflow map was rewritten to match the current code. ([#3])
- `main` is protected: every change needs a pull request that passes the automated checks. ([#4])
- Text files use the same line endings on Windows and Linux. ([#4])

## 2026-11-15

### Added

- **Browser simulator:** act as different roles, try three ready-made scenarios, and see every
  attempt in the audit log, including refused ones. ([#1])
- **Plain-English requests:** the rule-based agent drafts a quote from a sentence such as "we need
  sixty widgets and 2 support plans", and asks instead of guessing when something is
  unclear. ([#1])
- Managers see cost and margin; other roles do not. ([#1])
- Automated checks on Python 3.11 to 3.14, a checker for the fake data files, and a project
  overview. ([#1])

### Removed

- The first web demo, a simple form, which the browser simulator replaces. ([#1])

### Fixed

- On Windows, a rejected request sometimes ended in a dropped connection instead of an error
  message. ([#2])

## 2026-11-05

### Added

- **First working version:** exact decimal money, role permissions, manager approval, versioned
  price lists as evidence, an append-only audit log, a terminal demo, and a simple web form. It was
  committed directly, before the project used pull requests.

[#1]: https://github.com/thanhtq2701-alt/quote-sim/pull/1
[#2]: https://github.com/thanhtq2701-alt/quote-sim/pull/2
[#3]: https://github.com/thanhtq2701-alt/quote-sim/pull/3
[#4]: https://github.com/thanhtq2701-alt/quote-sim/pull/4
[#5]: https://github.com/thanhtq2701-alt/quote-sim/pull/5
[#6]: https://github.com/thanhtq2701-alt/quote-sim/pull/6
[#7]: https://github.com/thanhtq2701-alt/quote-sim/pull/7
[#8]: https://github.com/thanhtq2701-alt/quote-sim/pull/8
[#10]: https://github.com/thanhtq2701-alt/quote-sim/pull/10
[#11]: https://github.com/thanhtq2701-alt/quote-sim/pull/11
[#12]: https://github.com/thanhtq2701-alt/quote-sim/pull/12
[#13]: https://github.com/thanhtq2701-alt/quote-sim/pull/13
[#14]: https://github.com/thanhtq2701-alt/quote-sim/pull/14
[#15]: https://github.com/thanhtq2701-alt/quote-sim/pull/15
[#16]: https://github.com/thanhtq2701-alt/quote-sim/pull/16
[#18]: https://github.com/thanhtq2701-alt/quote-sim/pull/18
[#20]: https://github.com/thanhtq2701-alt/quote-sim/pull/20
[#21]: https://github.com/thanhtq2701-alt/quote-sim/pull/21
[#22]: https://github.com/thanhtq2701-alt/quote-sim/pull/22
[#23]: https://github.com/thanhtq2701-alt/quote-sim/pull/23
[#24]: https://github.com/thanhtq2701-alt/quote-sim/pull/24
[#26]: https://github.com/thanhtq2701-alt/quote-sim/pull/26
[#27]: https://github.com/thanhtq2701-alt/quote-sim/pull/27
[#29]: https://github.com/thanhtq2701-alt/quote-sim/pull/29
[#30]: https://github.com/thanhtq2701-alt/quote-sim/pull/30
[#31]: https://github.com/thanhtq2701-alt/quote-sim/pull/31
[#33]: https://github.com/thanhtq2701-alt/quote-sim/pull/33
[#34]: https://github.com/thanhtq2701-alt/quote-sim/pull/34
