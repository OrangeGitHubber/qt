# What we've done — plain-English changelog

Newest first. Each phase links to the technical details in
[how-it-works.md](how-it-works.md) and the reasoning in [decisions.md](decisions.md).

## An order QT stopped watching was treated as an order that never filled (2026-12-26)

QT waits about 6 seconds for an order, then cancels it. It used to look once, right
after the cancel, and believe what it saw. At the market open Alpaca was often
still busy: orders filled 10 to 20 seconds in, and once after 111 seconds.

| what happened | what QT wrote down | the result |
|---|---|---|
| part of a sell filled late | "did not fill" | the journal claimed shares that were gone, and every later sell was refused. Eight stocks were stuck, the oldest since August |
| a whole sell filled late | "did not fill", then sold **again** | another strategy's shares were sold, or the account went **short** (BAC, SCHW, TRV) |
| a buy filled late | "did not fill" | a position no strategy knew about or would ever sell |

All of it was on paper. With live money the second row is the dangerous one.

Now:

- After a cancel QT waits for the broker's **final** answer.
- If there is none yet, the order is remembered on its trade and checked every
  minute. **No second order goes out until the first is settled**, also after a
  restart. A buy still waiting shows as an open position without a price.
- A sell never asks for more than the account holds, for stocks as well as crypto.
  A short position counts as holding nothing.
- If an order stays undecided for 10 checks, Slack says so once.

## Crypto was losing to its own costs. A slow trend rule, and the evidence for it (2026-12-26)

Crypto paper trading has lost money for months. Measured over 4,918 of its closed
trades, against an independent price feed:

| per average trade | |
|---|---|
| what the coin did while we held it | **+0.16%** |
| buying at the ask and selling at the bid | -0.45% |
| fees | -0.45% |
| **what was left** | **-0.75%** |

The picks were not the problem; they were worth about a sixth of what they cost.
The journal could not show it, because fees are recorded per day and never
reach a trade's P&L.

26 possible triggers were then tested on 31 coins since 2020. **None moved price
by more than the cost within 4 hours**, including "up today", which most crypto
strategies here buy on. The full table is in [crypto-signals.md](crypto-signals.md).

What held up is slow, and it is now two switches on the strategy form (crypto and
stocks, both off by default):

- **Buy only while the daily trend is up**: the last finished day closed above at
  least 4 of its six averages (30, 40, 50, 60, 70 and 80 days).
- **Exit when the daily trend turns down**: above 2 or fewer. At 3 nothing
  happens, so a price sitting on its average does not trade every day.

The averages are fixed on purpose. No single one was clearly best, and a setting
would only invite tuning it to the past. A new template, **Crypto trend
(BTC + ETH)**, uses both. Its notes carry the results, including the bad years.

Corrected the same day: the template did not mention the VWAP entry rule, and
copying a template fills in anything missing with the form's default, which is on.
The first copy therefore had a rule that was never in the backtests. The template
now says off, and a test checks that a copy of any template keeps its rules.

Also fixed: **a Postgres price-history cache had stopped opening.** A rebuild
picked up SQLAlchemy 2.1, which expects a different Postgres driver than the one
we ship. QT now names its driver. Trading was not affected; scanner replays and
backtests that need the cache were. The built-in SQLite cache never had this.

And: **very large coin balances could not be sold.** A balance such as
8490806.945863125 PEPE has more digits than the computer's number format holds, so
QT asked to sell a billionth of a coin more than it had. Alpaca refused that every
minute for four months, with the stop long since hit. Crypto sales, including the
panic button, are now rounded down to digits that always survive.

## Nine ways the live book could be left unwatched, mislabelled or unreachable (2026-12-17)

A review of the live-mode series found places where live positions could end up
with nothing managing them while paper looked fine. All nine are fixed, each with
a test that was shown to fail without its fix.

| what | before | now |
|---|---|---|
| **Force-close** a live position | sold through the **paper** client — the live position stayed open at Alpaca | sells through the trade's own account; refuses if that account's keys aren't stored |
| **Lowering the master** below live | stopped exit management for open live trades, so stops went unwatched | the master caps what may **open**; exits and reconciliation keep running for every book with open positions. Only `off` stops everything |
| **Panic button** | paper first, and any paper error (502) skipped live entirely; trades were marked closed even when their sell failed | **live first**; each book's failure is reported, not raised; a trade whose sell failed stays open; each book is committed as soon as it's done; answers `ok: false` and lists every problem; the Settings note says "INCOMPLETE" |
| **Deleting live keys** with live positions open | silently orphaned them, and liquidate still said ok | answers 409 with the count; `?force=true` removes them anyway (audit-logged) |
| **No paper keys** | the tick returned early, so live trades got no exits; liquidate answered 409 | the clock comes from whichever account has keys; liquidate runs with live keys alone, and open trades in a book with no keys are reported |
| **Account tag** on live trades | stamped with the **paper** account number, so live trades showed on the paper equity chart | a separate `live_account_id`, read from the live account; the scoreboard markers show paper trades only; "current account" views include both accounts |
| **Strategy P&L / daily + weekly Slack summaries** | only the master switch's book — with the master on live, every paper strategy disappeared | P&L takes `?mode=` and lists the books with trades (Dashboard shows a book switch); summaries have one section per active book |
| **Dashboard LIVE button** | only confirmed for paper, so switching to live always failed with "Confirm to proceed" | asks the server, shows its warning (real money for live) and resends with the confirmation |
| **Paper track record** before going live | counted every paper trade the strategy ever made, so an edited config could go live at once | counts only trades made with the **current** settings; cosmetic changes (name, notes) don't reset it |

## "Not paper" meant "don't touch the broker". With live, it means the opposite (2026-08-10)

**Step three of live trading**, and the sharp one. Across the codebase, "does
this touch a broker?" was written as `mode == "paper"` — which silently made
*anything else* mean *do nothing*. That was a safe default while shadow was the
only other mode, and exactly the wrong one the moment live existed.

Four sites. Two would have broken live outright:

| where | what would have happened |
|---|---|
| `execution.open_trade` | a live strategy journals its entry and places **no order** |
| `execution.close_trade` | a live position falls past every order-placing branch to the journal update — QT marks the trade closed, books a P&L, and **leaves the position open at the broker with no stop and nobody watching it** |
| `jobs.reconcile_open_trades` | read the one global mode, so **live positions would never have been reconciled** — the only book where an unnoticed orphan costs real money would have been the only one nobody checked |
| `api.broker.liquidate` | selected every non-shadow trade and closed them through the **paper** client; the panic button would have errored on each live position and marked it closed anyway, reporting a flat book while the live positions stayed open |

All four now go through a named predicate, `places_orders`, deliberately written
as an inclusion list rather than `!= "shadow"` — a mode added later must default
to **not** trading and have to be added on purpose.

The master switch was the last gate in front of real money and the only one that
wouldn't have asked: it required confirmation for paper and would have waved
`live` straight through. It now confirms for both, says which account it's about,
and refuses live outright when no live credentials are stored.

Reconciliation and liquidation now run **once per book, each through its own
client**, and skip any book whose credentials aren't stored. The master switch is
a ceiling for both — at shadow, neither reaches for a broker at all.

## Live orders now reach a live account — and nothing else does (2026-08-10)

**Step two of live trading.** Step one made mode a per-strategy attribute; this
is the part that makes a live strategy actually reach a different broker.

QT now stores a **second** Alpaca key pair alongside the paper one, because the
whole point of per-strategy mode is that both books run at once. The engine
builds a client per mode and each pass uses its own.

**The invariant:** the live credentials appear with the live host and nowhere
else, and the live host appears with the live credentials and nowhere else.
Cross-wiring is not symmetric — paper keys against the live host just 401, but a
*paper*-mode client pointed at the live host places real orders while every label
in the app says paper. So the routing is one table, and it's asserted in both
directions.

Choices worth stating:

- **Shadow uses the paper credentials on purpose.** It places no order but does
  read quotes and bars, and those calls need a key. Handing it the live pair
  would leave the live account one bug away from the mode whose entire job is to
  touch nothing.
- **Equity is read per account.** Position sizing and the exposure rail are both
  fractions of equity, so running the live pass on the paper account's equity
  would size real money against imaginary money.
- **Live keys are verified against Alpaca's live endpoint before being stored.**
  Paper keys pasted into the live slot are rejected by Alpaca rather than by a
  guess of ours about key formats. Without that, they'd store fine and then fail
  every order — the worst outcome, since the UI would say live and nothing would
  trade.
- **Storing keys does not repoint `current_account_id`**, which tags new trades.
  The paper book is still running.
- **Live is gated on credentials existing**, not on a constant in the source. A
  source flag was the first design and was wrong both ways: too hard to turn off
  (needs a deploy) and too easy to turn on (one flip, for everyone). Deleting the
  keys is the fastest route back to unreachable, and it's a single endpoint.
- **One book failing doesn't stop the others.** An unreachable live account skips
  the live pass; paper keeps trading.

**You enter the live keys yourself.** QT verifies and stores them; no assistant
handles them. And storing them still isn't enough to move money — the strategy's
own mode and the master switch are both required, each with its own confirmation.

## Mode is now per strategy, so shadow, paper and live can run side by side (2026-08-10)

**Step one of live trading.** The engine ran in exactly one mode — a single
`engine_mode` setting applied to everything enabled — which makes "go live" an
all-or-nothing switch over every strategy at once. This account has 18 enabled
strategies, several of them named "tester".

Each strategy now carries its own mode. The global setting survives as a **master
switch and a ceiling**: a strategy runs at the *cooler* of (master, its own
mode). So setting the master to shadow stops the whole instance touching the
broker without editing 18 strategies one at a time, and the master can never
*promote* a strategy that you put somewhere safe.

That direction is the whole design. A `max()` where there should be a `min()`
would turn the global kill switch into a global go-live, so most of the new tests
exist to pin it down.

Other safety choices, each deliberate:

- **New strategies start in `shadow`** — the mode that places no order at all.
  You have to promote a strategy on purpose; it can never arrive somewhere hotter
  by omission. Clones and optimizer drafts inherit that, not their parent's mode.
- **Mode is not part of the ordinary save.** It has its own endpoint. Putting it
  on `StrategyBody` would let any form write it — including the optimizer's "save
  as draft", which builds a whole body out of a parameter search.
- **Heating up asks for confirmation; cooling down never does.** Reaching for the
  brake must not be the thing that asks you an extra question.
- **Existing strategies were backfilled from the current global mode**, read from
  the database rather than assumed, so upgrading changes the behaviour of nothing.
  Templates stay in shadow regardless — one carrying a hot mode would be cloned
  into a hot strategy by a single click.
- **Exits are keyed on the trade's own mode**, not on any strategy's. Demote a
  strategy to shadow and its open paper positions still get their stops watched.

**Live is built but deliberately not reachable.** The column, the grouping and
the ceiling are all real and tested, and the API refuses to *set* live: QT has no
live credentials and the broker layer still routes every order to the paper
endpoint, so a strategy marked live would place paper orders while claiming
otherwise. That is worse than refusing. Turning it on is a separate, deliberate
piece of work.

Worth recording: the pre-existing suite sets `engine_mode = "paper"` in eight
places but builds its trade rows directly, so none of it reached the new
grouping. The suite going green was not evidence any of this worked — the tests
that check it had to be written.

## Every reconciled close booked a profit, because it could not book anything else (2026-08-10)

A "reconciled close" is what QT does when a position leaves the account without
it seeing the exit. It then has to write down an exit price — and what it wrote
down was `high_water`, the highest price the position reached while held.

`high_water >= entry_price` by construction, so `(price − entry) × qty` **cannot
come out negative**. The live journal on 2026-08-10:

| | |
|---|---|
| reconciled closes | 105 |
| total P&L | **+$101.36** |
| sum of gains only | **+$101.36** |

Identical, so there was not one loss anywhere in the set. 105 for 105 is not a
good run, it is an arithmetic guarantee — and it flattered every strategy that
ever had a position reconciled.

**QT now asks instead of guessing.** Alpaca records every fill under account
activities, so the exit price was never unknowable, just never fetched. The last
sell of that symbol at or after the entry — the one that emptied the position —
is what gets booked.

When there is no fill to find (it aged out of the window, or the call failed),
the close books at the **entry** price so the P&L reads zero. Zero is wrong too;
it is chosen because it is wrong without leaning. An exit QT could not observe
must not be allowed to flatter the strategy that owned it. Each trade records
which of the two happened in its exit reason, so a zero from ignorance is never
mistaken for a genuine scratch.

The activities call is only made on cycles that actually close something, and a
failure downgrades to the zero-P&L fallback rather than raising — reconciliation
is the recovery path, and one that dies leaves the journal in exactly the state
it was called to repair.

Historic P&L is **not** rewritten. The 105 closed rows keep their numbers; there
is no honest way to recover a price that was never recorded.

## One strategy's exit could liquidate another strategy's position (2026-08-10)

The broker reports **one net position per symbol**. Once two strategies may hold
the same coin, the quantity Alpaca reports is both their lots added together —
and the exit path clamped to it:

    held = await _broker_held_qty(client, trade.symbol)
    if held is not None and held < trade.qty:
        sell_qty = held                      # <-- everyone's coins

So whenever a trade's journal read higher than the broker's total, the exit sold
the **whole symbol**, including lots belonging to strategies that had not asked
to exit anything. Their trade rows then stayed open against nothing, for ever.

Found in the live journal on AVAX/USD, with three strategies holding it at once:

    2026-08-06 09:14  SELL 14.7277 AVAX/USD  (strategy 18, trailing stop)
    2026-08-06 09:21  SELL 14.8231 AVAX/USD  (strategy 22, trailing stop)
    2026-08-06 10:04  SELL NOT SUBMITTED — 0.139527 left is worth $0.90
    2026-08-06 14:13  SELL FAILED — insufficient balance for AVAX
                      (requested: 15.055479, available: 0.13952706)

Strategy 27's trade had been open against a position that does not exist since
2026-08-07, and was the source of a quantity-mismatch alert every 15 minutes.

**The rule is now pro rata.** When the broker holds less than the open trades
claim between them, each trade may sell its own proportional share and no more.
The alternatives were both worse: first-come lets one strategy take another's
lot in full (the bug itself), and refusing to sell strands a falling position
with a live stop-loss against it — the one outcome an exit exists to prevent.
Pro rata is also the rule reconciliation already applies to the same shape of
problem, scaling each trade in a group "in proportion to its own size".

With no sibling trade the answer is `min(mine, held)` — exactly the old
behaviour, so the ordinary single-strategy case is unchanged. The P&L side
needed no change: the close already books on what the broker actually filled.

## Reconciliation was sending ~500 Slack messages a day (2026-08-10)

Five warnings a minute, repeating all day:

    PAPER QT's open trades total 15.1506 AVAX/USD but the broker holds 0.149527
    PAPER Alpaca holds 1e-09 DOGEUSD that QT has no open trade for
    PAPER Alpaca holds 1e-09 TEAM   that QT has no open trade for
    ...

**Two separate faults**, and both had to be fixed — either one alone leaves you
with a flooded channel.

**Dust was being read as a position.** `1e-09` is what Alpaca's paper broker
leaves behind a fully-liquidated position. QT's test for "is anything held
here?" was `abs(qty) > 1e-12` — a *float* epsilon rather than an economic one —
so a residue worth two ten-millionths of a cent counted as a holding you needed
to go and check. It is now judged in dollars where a price is known, and dust is
treated as **absent** rather than merely un-alerted: a trade whose broker
position has decayed to dust books a reconciled close, exactly as it already
does when the position is missing outright.

**Nothing suppressed repeats.** Both of these alerts are deliberately *not*
self-healing — they say "check manually" precisely because QT must not guess
which strategy drifted. So the condition survives by design until you act, and
reconciliation runs every 15 minutes: 96 identical messages per stuck symbol per
day. A repeat is now held for 24 hours per condition, keyed per symbol so one
noisy name cannot silence the next.

What did **not** change: neither alert became self-healing, and the audit log
still records the condition on **every** cycle. Only the notification is spaced —
a silenced problem and a solved problem must not look the same.

Your AVAX warning was real, and still fires: QT claims 15.1506 and the broker
holds 0.149527, which is 99% of a position missing. That is not dust and not a
crypto fee, and it is worth looking at.

## "Flatten before close" gives up where the return actually is (2026-08-08)

Measured on five large-cap US names over 318 sessions from this app's own bar
cache, splitting each day into the **gap** (previous close → next open, held
while the market is shut) and the **session** (open → close):

|      | $100 gap only | $100 session only | $100 buy & hold |
|------|---------------|-------------------|-----------------|
| MSFT | **118.96**    | 98.82             | 115.90          |
| AAPL | 114.15        | 128.83            | 149.91          |
| AMD  | **328.14**    | 152.44            | 486.58          |
| AAL  | **165.51**    | 96.09             | 158.87          |
| NVDA | **198.23**    | 101.27            | 197.09          |

On four of the five, every point of gain arrived overnight and the session
contributed nothing or lost money. NVDA's entire 97% is overnight; MSFT's and
AAL's sessions are net negative. The overnight period was also the **less
volatile** of the two on four of five — so a rule that guarantees a flat book at
the close is not trading risk for return, it gives up more return than risk.

Two things that do **not** follow, and are said explicitly so nobody builds them:
trading the gap instead is 318 round trips a year and loses to buy-and-hold on
all five names after 3bp; and none of it applies to **crypto**, which has no
session and therefore no gap.

Nothing was silently reconfigured — no live strategy was touched. What changed:
the one shipped template that flattens (`Template · Intraday scanner rider`) now
carries the measurement in its notes, where it used to say only that the setting
"guarantees no overnight gap risk". True, and half the ledger.

The audit that produced this also checked the rest of the surface: no preset
flattens, no other template caps holding inside a session, the schema defaults
are off, and the optimizer never searches either knob — so this cannot arrive by
machine. All four are now asserted rather than trusted.

## A DCA sleeve's backtest was replaying a different strategy (2026-08-07)

`DCA baseline sleeve (weekly)` is one of the presets in the dropdown. Backtest
one and you got a number. That number described a strategy you were not running.

Live, a DCA sleeve buys its fixed symbol list **on a calendar** — the engine
hands it to a separate path and never looks at the momentum rules at all, so the
"+3% day · above VWAP" on the card is dead, and each scheduled buy is an
independent lot. The backtester has no such path. It evaluated the momentum
rules the engine ignores, and never bought on the schedule that is the whole
point of a sleeve.

The optimizer made it worse: it would happily spend an hour **tuning rules that
do nothing**, then write the winner back onto the strategy.

**It now refuses, and says why.** Backtest, parameter search and basket sweep
all decline a DCA sleeve with an explanation of what would otherwise have been
wrong. Refusing is not the finished job — simulating the cadence is — but a
number that quietly describes a different strategy is worse than no number.

**Why not just simulate it?** Because of the lots. A sleeve can hold several
lots of one symbol at once, and both bar loops in the backtester store open
positions keyed *by symbol* — one per symbol, by construction. Every exposure
total, exit walk and safety-rail check reads that shape. So this is a structural
change rather than a missing branch, and it is written down rather than
attempted at the end of a long day.

One thing worth knowing: a daily-bar DCA backtest used to "work". It returned a
result and no warning. That is the case this removes.

## Delete now asks first, and three smaller papercuts (2026-08-07)

**Delete had no confirmation.** It sat next to Pause and Clone and fired on the
first click — on rows that may be armed and holding positions. It now shows what
you are about to lose: the name, whether it is enabled, and how many positions
are open. Verified against a live row that was enabled with an open position,
which is exactly the misclick that used to cost you something. If the server
refuses (a strategy with trade history is never deletable — that rail is
deliberate) the dialog stays open so you can read why.

**Fourteen pills were pulsing at once.** The "enabled" badge had a breathing
glow, which works when one item differs from its neighbours and becomes noise
when every armed row does it. Now a steady glow — what reduced-motion users
already got, and it turns out to be the better default for everyone.

**"Newest first" now says "Recently added"**, because it sorts by when a
strategy was created and the old label could equally have meant "recently
armed".

**A copy no longer claims it was optimised.** Cloning a strategy links it to its
parent so the family tree works, and the app was reading that link as "an
optimizer search produced this" — stamping every copy with an optimisation date
for a search that never ran, which then showed up in the lineage panel. The
clone already refused to copy the search *length* for exactly this reason; the
date now follows the same rule.

## "Today" and "Day" now say which "today" they mean (2026-08-07)

The same column meant two different things depending on what you were looking
at, with one label and no explanation anywhere near it:

- a **stock** is measured from the previous session's **close**, so the number
  resets at 09:30 ET and sits still overnight;
- **crypto never closes**, so there is no previous close to measure from — it is
  a **rolling 24-hour** change, always comparing against this moment yesterday,
  and it keeps moving all night.

A stock at +3% and a coin at +3% are therefore not the same claim, and the entry
rule that reads this column (*Min gain today*) inherits the split. The
explanation existed, buried in the glossary with nothing linking to it. All three
headers — Scanner's "Today" and both "Day" columns on a strategy — now carry the
usual **?**.

**And a check that was missing entirely.** An `InfoTip` pointing at a glossary
entry that doesn't exist renders *nothing* — no error, no empty box, just a
missing "?" that looks exactly like a deliberate choice. Nothing tested that.
Now every tooltip key in the app is checked against the glossary the app really
builds, including the ~30 that reach it indirectly through wrapper components.

## The card now shows which MACD you're actually using (2026-08-07)

`require_macd_bullish` rendered as a bare **"MACD bullish"** with no numbers, so
a strategy on 5/13/4 and one on the default 12/26/9 had identical cards while
trading on different signals. A non-default MACD reads **"MACD bullish
(5/13/4)"** now; the default stays short, because printing "(12/26/9)" on every
strategy would bury the one case worth noticing.

The exit signal gets the same treatment — entry and exit read the same periods,
and labelling one but not the other is how a pair drifts apart.

This also stopped being cosmetic earlier today: the daily-bars fetch is now
sized from your MACD's `slow + signal`, so those numbers decide how much history
loads and how long the warm-up runs. A setting with that much reach should not
be something you have to open the editor to discover.

**The durable half.** The card already had a test asserting that every entry and
exit rule which can be switched on changes the summary. The periods slipped past
it because they are not rules — they live in their own config block, and the
invariant never looked there. It does now, one period at a time, so changing only
`signal` has to show up.

## Three form decisions that got the asset class wrong (2026-08-07)

All three were written inline, all three looked obviously right, and each was
wrong for exactly one of the two asset classes — because none of them asked
which one you were on.

**A crypto backtest that took no trades said crypto was free.** The note branched
on "were any fees charged", and zero fees is also what a run with zero trades
looks like. So it announced that Alpaca charges no commission — about the single
largest cost a crypto strategy carries. Crypto is 0.15–0.25% per side; on BTC
that is roughly 98% of the entire round-trip cost. It now says no trades were
taken, and what you would actually pay.

**Turning on "limit entries to a time window" seeded 09:30–15:30 on crypto.** A
US session on a 24/7 market silently discards about three quarters of the day.
Switching a strategy to crypto already cleared that pair for exactly this
reason; the checkbox put it straight back. Crypto now starts at the whole day,
so switching the toggle on restricts nothing until you narrow it yourself.

**Two warnings told crypto strategies to change a control they cannot see.**
Both the tight-stop and the VWAP warning end with "set Trading style to
Intraday" — and Trading style is not rendered for crypto at all. They are stock
warnings now. (Swing mode does nothing for crypto in any case: the engine
disables that deferral outright for a 24/7 asset.)

All three moved into `strategyForm.ts`, where a test can execute them instead of
searching the page for them.

## Long MACD settings now fetch enough history to work (2026-08-07)

If you set a MACD slower than the 12/26/9 default, the backtest fetched the same
120 days of history it always did — and a 100/50 MACD needs about 300 days
before its signal line exists at all. The indicator was then **undefined** over
the opening stretch of the window, and an undefined MACD does not complain: it
silently refuses every entry that asked for it. The symptom is a strategy that
mysteriously never fires, with nothing in the report pointing at the cause.

The window is now sized from your own periods, the same way it already was for
ATR. **Defaults are unchanged** — 12/26/9 asks for less than the 120-day floor,
so every existing MACD strategy fetches exactly what it did yesterday.

## Two rails were already fixed; the to-do list had not caught up (2026-08-07)

Checked before changing anything, and both turned out to be done:

- The replay's daily trade limit and daily-loss kill switch already reset at the
  New York boundary, matching the live engine, rather than at midnight UTC.
- Stablecoins are already skipped when the cache is read, so a backtest cannot
  trade a USDC pair the live engine refuses.

Both landed in an earlier session and stayed on the list. Recorded here because
"already fixed" is worth as much as "fixed" when you are deciding what to trust.

## The backtest no longer sells when the market is shut (2026-08-07)

A backtest could stop out at 08:15 in the morning or flatten at 16:30 in the
evening. The live engine cannot do either — it checks the broker's clock and
skips stock exits outright while the market is closed — so every one of those
sales was a trade the report showed you and your account never made.

The entry side was fixed back on 2026-08-04. The exit side was left, on the
reasoning that changing it "moves every stop, target and trailing exit in the
suite". That estimate turned out to be wrong: it moved none of them, because
every existing test already sat inside trading hours. The real cost was one
afternoon.

**How big is it?** Measured against your own cached bars, not guessed: the
15-minute stock series runs **08:00 to 16:45 New York time, 36 bars a day**, of
which only 26 are inside the 09:30–16:00 session. **Ten bars a day — 28% of
every decision the backtest makes — were moments the engine was switched off.**

Two halves, because the obvious fix breaks something quietly:

- Exits are now refused outside the session, in both the single-strategy and
  the portfolio backtester. The high-water mark used by trailing stops stops
  updating there too: the engine cannot trail a stop against a price it never
  looked at.
- **"Flatten before close" had to be moved with it.** It fires on the last bar
  of the day, and the last bar of an 08:00–16:45 series is 16:45 — outside the
  session. Gate the exits without moving it and the rule silently never fires
  again, leaving positions overnight, which is the exact opposite of what it
  promises. It now fires on the last bar the market was actually open for.

Crypto is untouched: a 24/7 book has no session to be outside of. Daily
backtests are untouched: a daily bar is a whole session rather than an instant
inside one, and it is stamped outside trading hours by design.

**What this means for your old results.** Any intraday stock backtest run before
today may show exits that could not have happened. Re-run anything you were
relying on. Crypto and daily-resolution results are unaffected.

## A DCA sleeve's card no longer claims entry rules it never uses (2026-08-07)

Same audit, third row — and this one was not a wrong number, it was a wrong
row. A dollar-cost-averaging sleeve buys its fixed symbol list **on a calendar**;
the engine hands it to its own path and never once looks at the momentum rules.
The Entry row rendered them anyway, so a sleeve that buys every Monday come
what may described itself as

    +3% day · above VWAP

Two rules named, neither of them running. It now reads

    every 7 days on schedule — entry rules don't apply

The exit half of the card already knew DCA sleeves were different ("no exit
rules — held"); the entry half didn't.

The same override reaches the **Sizing** row, which was fixed only hours ago:
scheduled lots are always bought at the fixed dollar amount, so a sleeve with
ATR risk-sizing switched on says `ATR risk $50 unused — DCA lots buy the fixed
size` rather than pretending the risk budget is in force.

**The market-regime filter moved to the Entry row**, where it belongs — it
blocks *buys* when the S&P 500 is under its 200-day average. Only the override
is named (`buys even when SPY is below its 200-day`), because leaving it alone
is the default and whether the filter runs at all also depends on the
account-wide setting, which a card can't see. Stock strategies only; crypto has
no S&P regime to ignore.

One thing found and deliberately **not** changed: the MACD periods (12/26/9 by
default) still don't appear next to "MACD bullish". They tune how the signal is
measured rather than which rule fires, same as the ATR period — but if you ever
run a non-standard MACD, the card won't tell you.
## The pre-search generation warning now says which history was already used (2026-08-07)

Picking a strategy on the Optimizer already warns you, before you start, that it
came out of an earlier search — "Generation 3: this strategy came out of 2
earlier searches". That warning was missing its most useful sentence, the one
the result-side version has: whether those earlier searches used **the same
window you have set right now**.

It was half-built rather than absent. The count existed, it was just never
displayed, and it was counting the wrong thing — every ancestor with a recorded
day count, instead of the ones matching the History (days) box sitting three
lines above the warning. So it would have claimed a match no matter what you
typed there.

Now the warning ends with one of:

- *That earlier run used the same 180-day window.*
- *2 of those earlier runs used the same 180-day window.*
- *The earlier runs used different spans (200, 180 days).*

The last one is not a reprieve, and the sentence after it still says so: every
window ends today, so a 200-day run contains the 180-day one. Changing the day
count is not fresh data. New symbols, or waiting, is.

The wording now matches what the result prints when the run finishes, because
the two were computed by different code that disagreed about the same question.

## The strategy card now says how a position is actually sized (2026-08-07)

The Sizing row said **$100 / trade** for a strategy that was not using $100 per
trade. With **Risk $ per trade** switched on in the ATR section, the size is
worked out from your risk budget instead — $50 of risk, spread over however far
away that symbol's ATR stop sits — and the $100 is only the fallback for when
ATR can't be worked out. Exactly the same substitution the trailing stop had one
row up, found in the same place a day later.

The row now names whichever mode is running:

    risk $50 / trade (1.5×ATR stop) · $1,000 sleeve & per-trade cap · max 3 positions

The sleeve gets the extra words because with risk-based sizing it does a second
job: every computed size is capped at it, so on a calm, steady name the sleeve
**is** the trade size.

Four more things that were set and invisible now show up:

- **A risk budget with no ATR stop does nothing.** Risk-based sizing divides by
  the stop distance, so without an ATR stop there is nothing to divide by and
  the engine quietly falls back to the fixed dollar amount. The row now says
  `ATR risk $50 unused — needs an ATR stop` rather than letting the editor imply
  it is in force.
- **Market orders + fractional shares.** Off, a stock buy is rounded down to
  whole shares — $100 per trade buys none of a $400 name and the buy is skipped.
  On, it buys about a quarter of a share. Same $100 on the card, opposite
  outcomes. (For crypto only the order type changes, so that is all it claims.)
- **Letting a strategy double up on a symbol another one holds** — your real
  exposure to that name is then the sum of both positions.
- **Ignoring the market-regime filter**, on stock strategies, where it fires.

As with the entry and exit rows, the suite now fails if a new sizing or risk
field is added to the backend and nobody decides whether the card should say so.

## The strategy card now names every rule that is actually running (2026-08-07)

"max $20 swing trader" summarised itself as **trail 6% · stop 1.5×ATR · target
100%**. One of those numbers was wrong and one whole rule was missing.

The trail was not 6%. With the ATR trail switched on at 1.5×, the fixed 6% is
only the **fallback** for when ATR can't be worked out — the editor's own help
text says exactly that, one click away. The card substituted the ATR multiple
for the hard stop and then didn't do the same for the trail, so the two halves
of the same line disagreed about the same idea.

And **"give back at most 20% of the gain" was nowhere on the card at all.** That
rule sells your position; it had been running unmentioned since the day it was
added, because the summary was written by hand and nothing made it keep up.

Both are fixed, and the class of bug is fixed with them. The summary now names
every entry and exit rule that is switched on — the price band, the RSI band and
the RSI cross, the entry time window, max holding time, flatten-before-close,
the VWAP and MACD exits, the RSI exits, the SPY-regime exit, and rank rotation —
each appearing only when it is on, so a simple strategy still reads in one line:

    trail 1.5×ATR · stop 1.5×ATR · target 100% · give back 20%

A buy-and-hold DCA sleeve, which is allowed to run with every exit off, now says
"no exit rules — held" instead of "trail 0% · stop 0%", which read like a stop
set at the worst possible level.

Slippage stays off the line on purpose: it prices an order once the decision is
already made, and never decides whether to trade.

The suite now fails if a **new** rule is added to the backend without the card
learning about it — which is the only reason the give-back went missing.

## Ticking an overlay now puts its number in the readout (2026-08-05)

SPCE's detail chart with **RSI** and **Rel. strength vs SPY** ticked showed both
lines on the chart and neither number anywhere. Hovering gave the price, the
date, and the change since the start of the window — nothing else. To read the
RSI you had to eyeball the height of a line against a gridline.

The hover readout only ever knew about the overlays drawn on the price panel
itself. Everything in a sub-panel below it — volume, MACD, RSI, relative
strength — contributed nothing, and Bollinger got a colour swatch with no value.

Now **every overlay you switch on reports its value for the day you're hovering**,
and an overlay you switch off reports nothing: 50/200-day MA, EMA 9 & 21, the
ATR-stop level, Bollinger (upper / middle / lower), volume, MACD (line, signal
and histogram), RSI, and relative strength. Each number carries the colour of
the line it belongs to, so the figure and the curve identify each other.

An indicator that isn't defined yet reads "—" rather than a broken number — a
200-day average has nothing to say on day 40, and now it says so.

## "1,737 symbol-days at daily resolution" was scaring you about nothing (2026-08-05)

A 720-day crypto scanner replay reported that number, with a caveat beneath it
about held positions — "no chance for a stop to fire". Read together, that says
1,737 days of positions going unwatched, and the obvious conclusion is that the
bar cache is broken.

It wasn't. The two halves of that sentence count different things. The NUMBER
covers the whole scanner pool — every symbol-day anywhere in the universe that
fell back to a daily bar, most of them days you held nothing in that name. The
CAVEAT is about days a position was actually open, which is the only case where
a stop is left waiting for a daily close.

On that run those were zero. Verified independently: the replay's held-position
fill pass, which runs after the first replay and has no request cap, downloaded
not a single bar, because every day a position was open already had 15-minute
bars.

So the caveat now reports both, and says which is which: "1,737 symbol-days were
checked at daily resolution — none of them while you held a position." When that
second number is zero it says so plainly instead of implying the opposite; when
it isn't, that is the number worth reading.

## A trailing stop wider than the gain can only lose (2026-08-05)

Looking at where the give-back actually happens turned up something worse than a
tuning problem. On every losing trade, the trailing stop that fired was WIDER
than the entire gain it was protecting:

    PLTR    peaked +7.4%   trail 13.60%   ended -7.3%
    GOOGL   peaked +4.2%   trail  8.24%   ended -4.5%
    AMZN    peaked +4.7%   trail  6.99%   ended -3.4%

A trailing stop 13.6% wide on a position that only ever rose 7.4% sits BELOW
what you paid for its entire life. It cannot lock in a profit; the only thing it
can do is book a loss. It was a second stop-loss wearing a trailing stop's name,
and no choice of ATR multiple fixes it — the multiple is a share of the PRICE,
and the thing worth protecting is a share of the GAIN.

So there is a new exit: "Give back at most X% of the gain". At 25%, a position
that peaked +170% sells at +127%; one that peaked +5% sells at +3.75%. The
tolerance grows with the move, so it sits far away during a big run and close
during a small one — and it can never turn a winner into a loser, because the
sell price is always above your entry.

It is an ALTERNATIVE to the take-profit, not a partner. A take-profit caps how
far a position can run; this one caps only how much of a run you hand back. If
you want to ride a spike and still leave near the turn, this is the setting —
and a take-profit is the setting that guarantees you cannot.

## The basket sweep now sweeps YOUR strategy (2026-08-05)

Sweeping the trend-follower template returned "Health Care looks good", and
clicking **Create draft** produced a strategy with no ATR settings and a
stop-loss nobody recognised.

The reason: the sweep never looked at your strategy. It ran a hardcoded
plain-momentum config — 2% min day gain, 5% trail, 4% stop, no ATR block at all —
against every basket, and the draft saved *that*. So it answered "which basket
suits a momentum template you never configured", which is a different question
with different entries, different ranking and different stops.

The sweep now takes the strategy you have selected and searches **its** rules
against every basket, which is the point of the feature: one test of one strategy
across every theme, instead of editing the universe fifteen times. The bar
download is extended by that strategy's own warm-up, so a MACD or ATR strategy
has a defined signal on day one rather than being blind for its first ~35 bars.

**Create draft** now clones the swept strategy with the winning basket and the
tuned values, carrying across everything the search didn't touch — ranking,
sizing, swing mode, the regime setting. And like cloning, it asks what to call it
rather than inventing a name you then have to find and change.

## The optimizer was tuning a knob that does nothing (2026-08-05)

Asking for 40 combinations and being told "5 of ~9" is not a bug — the number
you type is a CEILING, and the search stops early when the grid holds fewer
distinct combinations than that. But looking into it turned up three real faults,
all introduced the same day as the rules they concern:

* **The fixed trailing stop was still being searched when the ATR trail is on.**
  With `trail_mult` set, the trail is a multiple of the symbol's own volatility
  and the fixed percentage is never read at all — so the search spent a whole
  dimension of its grid proving a knob does nothing, and reported a "best"
  trailing stop that had no effect on any result. The same rule already existed
  for the hard stop; the trail just never got it.
* **`atr_trail_mult` itself couldn't be searched**, so the setting that actually
  governs the trail was invisible to the optimizer.
* **`rsi_cross_above` couldn't be searched**, which meant the defining setting of
  a dip-buying strategy — the level it crosses up through — was the one thing a
  parameter search could not tune. `exit_rsi_below` was missing for the same
  reason.

All three now behave like every other knob: searched when switched on, ignored
when off (a search tunes what you use, it never turns a rule on for you).

## MACD ranking was doing the same sum seven times a day (2026-08-05)

An optimizer run on the Trend Follower template over ~30 symbols crawled. The
cause was the ranking metric added earlier the same day.

The ranker runs on every BAR, and the MACD metrics read only the daily prefix —
no live price is injected, deliberately, so the value cannot change during a day.
On hourly bars that meant three full exponential-average passes over ~120 daily
closes, per symbol, seven times a day, for an identical answer each time.
Measured at 30 symbols it made ranking by MACD **4.1x** the cost of ranking by
today's move.

Now computed once per symbol per day. **2.9x faster**, and the trade list,
equity curve and ranking report are byte-identical with the cache on and off —
verified by running the same backtest both ways and diffing, not by assuming.

The other daily metrics can't do this and shouldn't try: RSI and the window
returns deliberately mix in the bar's current price, so their value genuinely
does move during the day.

## The DCA template was the wrong shape, and is gone (2026-08-05)

The first template set included a buy-and-hold DCA sleeve, justified as the
baseline the other strategies had to beat. Two things are wrong with that.

A sleeve that never sells locks capital up indefinitely in a tool whose whole
purpose is turning it over. And the comparison it existed to provide is
**already drawn on every backtest chart** — the cyan buy-and-hold line is equal-
weight ownership of the strategy's own symbols, which is exactly the "should I
have just held?" question, answered for free with no capital committed.

It has been replaced by a **Basket rotation** template, which is the style that
was actually missing: medium-term, and mechanically different from the other
three in that it never judges a symbol on its own merits at all.

Seeding now also DELETES templates that have been retracted, so the DCA one
disappears on the next restart rather than sitting in your list forever. Only
rows marked as templates are touched — a strategy of your own is never at risk,
even one whose name starts with "Template".

## Clone asks what to call it (2026-08-05)

Clone used to append " (copy)" and drop the new strategy into the list, leaving
you to find the row and rename it — two steps for something you already knew the
answer to when you clicked the button.

It now opens a small dialog with the name pre-filled and selected: press Enter to
accept the suggestion, or just start typing to replace it. Cloning a template
suggests the template's name without its "Template · " prefix, since the copy is
not one; cloning an ordinary strategy keeps the "(copy)" suffix so the two stay
apart if you do just press Enter. A blank name disables Create rather than
quietly falling back to a default.

Built as an option on the existing confirmation dialog rather than a second
component, so the focus trap, Escape handling and click-away behaviour have one
implementation. The one behaviour that differs is which control takes focus: a
confirmation focuses Cancel, because a destructive button under the default
focus ring turns a reflexive Enter into a sold position — a naming prompt
focuses its field, because you opened it in order to type.

## Four strategy templates you can clone (2026-08-05)

A day spent working out why one strategy kept underperforming produced the same
answer over and over: settings belonging to DIFFERENT trading styles had been
stacked on one strategy. A dip-buying entry carried three trend confirmations,
each measured as near-incompatible with it, and the result took four trades in
three months.

So the four styles are now shipped as templates, each internally coherent:

* **Dip buyer (mean reversion)** — RSI crossing up through 35, no trend
  confirmations at all, ATR stop and trail, 12% take-profit to bank the move
  before the trail hands it back.
* **Trend follower** — the opposite thesis. Min day gain, above VWAP, MACD
  bullish, ranked by *MACD momentum building*, wide trail and deliberately no
  take-profit. This is the style that owns the stock that doubles.
* **Intraday scanner rider** — the day's movers, swing mode OFF, a 10:00–15:30
  entry window and flatten-before-close. Flat overnight.
* **Basket rotation** — ranks the whole list by 30-day return and holds the
  strongest 5, swapping them out as leadership changes. It never judges a symbol
  on its own; a position is sold because something else got better. Rotation is
  the exit, so the trailing stop and take-profit are deliberately off.

Each carries long notes explaining what it is, what NOT to add to it, and how
much evidence is actually behind it — only the dip buyer has been measured, and
only weakly. That honesty is deliberate: a template that reads like a
recommendation would be worse than none.

**They can only be cloned.** A template cannot be enabled, edited or deleted, so
it stays a fixed reference rather than drifting into a half-configured live
strategy. The clone is an ordinary strategy with no restrictions at all.

## "Min gain today: 0" was never off (2026-08-05)

Strategy 31 was built around the RSI crossing with the minimum day gain left at
0, and the backtest still blocked 321 symbol-days with "day gain below the
minimum" — a minimum the settings page showed as absent, because it hides zeros.

It was not absent. Every other optional entry rule is skipped when it is zero;
this one is not. The test is "today's move is at least this number", so at 0 it
means **must not be down today**. Invisible on a momentum strategy, which wants
that anyway. Fatal on a buy-the-dip one, where the stock has just stopped
falling and is usually still red.

**0 now means OFF**, like every other optional rule on that page. The first fix
kept 0's old meaning to avoid loosening existing strategies, but there are none
using it, so the trap is gone rather than documented.

A NEGATIVE value is still a real threshold — "-5" means "it may be down today,
but no worse than 5%" — which is why the floor is -100 and why the rule tests
"is anything set" rather than "is it positive".

## The RSI crossing needs daily bars, and said so in the wrong words (2026-08-05)

"Favorites - optimized 4 aug v2 no macd" was built around the new RSI crossing,
run over three months, and took four trades for 0%. The chart blamed "279x RSI
outside the entry band" — on a strategy with no band configured.

One cause, two symptoms. The backtest API asked "does this strategy need daily
bars?" in three separate hand-written places, and the new RSI direction rules
were in none of them. So no daily bars were fetched, and the replay fell back to
computing RSI from its OWN bars — hourly ones. "RSI three bars ago" then meant
three HOURS ago instead of three sessions, which is not the signal the live
engine evaluates, and the crossing effectively never fired.

The wrong words were separate: every rejection mentioning RSI was filed under one
label, so the crossing's own "hasn't crossed up yet" was reported as a band that
did not exist. It now has its own.

This is the third time in two days that a new rule has been added to the engine
and quietly ignored by a gate that decides what data to fetch. The other two were
the ATR trailing stop and the RSI exits on the live side. Each was invisible —
the feature is configurable, the tests pass, and it simply never fires. The RSI
test is now written once and called from all three places, rather than being a
fourth copy waiting for the next rule.

## RSI as a turn, not a level (2026-08-05)

Every rule on "Favorites - optimized 4 aug v2" asked the same question — *how
far has this run* — and none asked *which way is it going now*. Rank by highest
RSI, then require a 1% up-day, a price above VWAP, and an already-bullish MACD.
Six of its seventeen trades exited on the hard stop, meaning they fell below the
entry price without ever setting a high water mark.

A static RSI band doesn't fix that: "min RSI 30" admits a stock sitting at 32
and rotting there for six weeks. So RSI can now be read as a DIRECTION:

* **Buy as RSI crosses up through** (entry) — takes the trade only in the window
  where RSI was at or below the level a few sessions ago and is above it now.
  30 is the classic level: coming up out of oversold. A name that has been above
  the line for weeks never qualifies.
* **Sell if RSI drops below** (exit) — the mirror of the existing overbought
  exit. That one takes profit on froth; this one leaves when momentum is gone.
* **Exit when RSI turns down** (exit) — sells as soon as RSI is below where it
  was three sessions ago, wherever it sits. An RSI of 61 that was 68 three days
  ago still looks healthy and is usually the moment a move stopped working.

Entry fails CLOSED (an unknown RSI is not a green light) and the exits fail
OPEN (a data blip must never liquidate the book) — the same asymmetry the MACD
rules already use.

One honest warning, also in the tooltip: the crossing pairs badly with "require
MACD bullish". MACD lags, so a stock that has just turned up rarely has a
bullish daily MACD yet, and switching both on can mean almost nothing qualifies.

## Rank by MACD, as strength or as acceleration (2026-08-05)

"Favorites - optimized 4 aug v2" was ranking its 19 names by RSI, highest first,
and then requiring a 1% up-day, a price above VWAP, and an already-bullish MACD
to buy. Every one of those four conditions selects for "has already run".

The record showed it plainly: 17 trades, an 11.8% win rate, and 6 of them exited
on the HARD stop — meaning price fell below the entry without ever setting a high
water mark. A third of the entries went down from the moment they were made.
That is also why widening the trailing stop had changed nothing: a wider trail
helps a position that goes up first, and does nothing for one that never does.

So there are two new ranking metrics:

* **MACD strength** — how far the MACD line is ahead of its signal, as a % of
  the share price. The percentage is the point: raw MACD scales with price, so on
  the same day DELL's read +13.44 and AAL's +0.029 purely because one is a $400
  stock and the other a $14 one. Ranking the raw number sorts your list by how
  expensive it is and calls the result momentum.
* **MACD momentum building** — how fast that gap is GROWING over three sessions.
  This is the early one. A MACD gap is widest late in a move, so ranking on the
  level repeats the RSI mistake in a different costume; ranking on the rate of
  change favours a name that is accelerating over one that is high and flattening.

Both use the strategy's own MACD periods and the same 120-day history the MACD
entry signal already uses, so a strategy that ranks and gates on MACD is reading
one indicator rather than two that quietly disagree.

## The trailing stop can size itself to each symbol (2026-08-05)

The hard stop has been able to scale with a symbol's own volatility for a while
(`ATR stop`). The trailing stop — the setting that actually decides how long a
winner is allowed to run — could not, and it turns out that's the one where a
single fixed percentage hurts most.

Measured on "Favorites - optimized 4 aug v2". Its 19 names ranged from a 0.5%
median daily move (SPY) to 3.8% (AMD). Against one 3% trailing stop:

* DELL exceeded the *entire* trailing stop on a **median** day, and on 37 of 60
  sessions. The stock ran +93% over the window and is 56% of that strategy's
  buy-and-hold benchmark — but a 3% trail cannot hold it through a normal week.
* SPY, at the other end, never came close to a 3% pullback, so the trail did
  nothing at all.

Tight enough for the calm names means selling the volatile ones on an ordinary
day. So `ATR trailing stop (× ATR)` now sits beside the ATR hard stop and works
the same way: the trail becomes your multiple × that symbol's own daily ATR,
recalculated as it goes. Either can be used without the other. The fixed
percentage stays as the fallback for when ATR can't be computed, so a position
is never left without a trailing stop, and the exit reason now reads
"ATR trailing stop: 4.20% ≥ 3.75% off high $118.40 (2.5× ATR 1.50%)".

Honest caveat: this was built after widening that strategy's fixed trail from 3%
to 10% changed its result by 0.19 points. So the trail width is evidently *not*
what is holding that particular strategy back. The setting is still wrong for a
mixed list and worth having — but it is not a fix for a flat curve, and the hunt
for what is actually ending those trades continues.

## The rotation setting is visible wherever it still sells (2026-08-04)

The same setting again, from the owner's side. Werner could not find the
control that was selling his winners, and he was right that it wasn't there:

* With "Rank & trade only the top N" switched **off**, the rotation checkbox was
  hidden entirely — while the saved value stayed on and kept selling. The only
  two ranking-ish words on the page were a checkbox that was off and a metric
  dropdown, so the honest reading of that screen was "ranking is not on".
* With ranking **on**, the checkbox was there but folded away inside "Advanced
  exit options", which is collapsed by default.

Now the checkbox shows for any fixed symbol list regardless of the ranking
setting, its label names the metric it ranks by ("leaves the top 10 by today's
% move") instead of just "the top 10", and when entry ranking is off it says in
so many words that every symbol is still a buy candidate but holdings that drop
out get sold. The exit fold opens by itself when rotation is on, and stays open
when you clear it, so unticking the box doesn't collapse the section under your
cursor.

The rule this came from: a control may be hidden when it does nothing. Not when
it is acting.

## Rotation follows the rotation setting, not the ranking one (2026-08-04)

Found on "Favorites - optimized 4 aug v2", which has ranking switched OFF and
rotation switched ON — a combination the settings page lets you make.

Live rotates in that case: it ranks your symbol list and sells anything that
falls out of the top N, whatever the ranking checkbox says. The backtester,
which only learned to rotate last night, refused to — it was asking whether
ENTRIES were ranked, which is a different question from whether the strategy
rotates. So a backtest of that configuration simulated a strategy that holds
where the real one would sell.

The two settings are genuinely separate — one cuts which names you may BUY, the
other sells what you already HOLD when it drops out — and the replay now treats
them separately, as live always has. Turning ranking off still means every name
is a buy candidate; it no longer means rotation quietly stops.

## Max open positions is now 1,000 (2026-08-04)

It was 50, which arrived in the original scaffolding with no reasoning attached
and sat oddly beside its neighbours — 200 trades a day and $10M of exposure were
allowed, but only 50 positions.

The count was never really the safety rail anyway. Against a $15,000 exposure
cap, 1,000 positions is $15 each, so the exposure limit binds long before the
count could. What the ceiling actually prevents is a typo — a stray zero that
would shred the account into dust positions.

If you want something other than 1,000, set `QT_MAX_TOTAL_POSITIONS` on the
container. That is deliberately a server-level act rather than a click in the
app, the same treatment leverage gets: widening what the account may do should
take more deliberation than a form field. A nonsense value falls back to 1,000
rather than stopping the container from starting.

Every limit now comes from one definition in the code, and the Settings page
reads it from the server — so the number a field enforces and the number printed
under it can no longer drift apart.

## Settings tells you the limits before you hit them (2026-08-04)

Typing 1000 into "Max open positions" produced *"max_total_positions: Input
should be less than or equal to 50"* — a field name that appears nowhere on the
page, in a neutral grey banner, while the cursor sat in a different box
entirely. The form sends every setting at once, so the rejection was about a
field you weren't looking at, and nothing on screen had ever mentioned 50.

Every risk field now shows its accepted range under the input (1–50, 1–200,
0–720 hours) and enforces it in the browser, so an out-of-range value is caught
against the right field before it ever reaches the server. If a save is still
rejected, the message is red and announced to screen readers, names the field in
the words printed on the page rather than in code, outlines the offending input,
repeats the reason beneath it, and puts your cursor in it.

## Once one trade differs, the rest are consequences (2026-08-04)

The last SPY mystery on "FAANGs - optimized 2 aug" turned out not to be a bug at
all, and the answer changes how the whole report should be read.

Both sides rotated out of SPY at 18:53. Your fill closed a few cents green; the
replay's, seconds earlier, closed a few cents red. A red close arms the
24-hour after-loss cooldown — a rail your engine has too and applies exactly the
same way — so the replay was locked out of SPY for the rest of the day while you
re-entered twice. Same rule, correctly applied, to two accounts that were no
longer in the same state.

Nothing about the rails is wrong, so nothing about them changed. What was wrong
is that the report presented every later row as independent evidence. Cash, free
position slots, cooldowns and the makeup of a ranked top-N all depend on what
came before, so one early difference re-writes everything after it. Somebody
counting eight mismatches was counting one difference and seven of its children.

The report now names the FIRST place the two sides differ and says plainly that
rows below it are largely downstream of it — that is the row worth understanding,
and explaining it is what moves the rest. And where the replay's own earlier
losing exit is what blocked a later entry, the row says so instead of implying
your entry rules disagreed.

Practical consequence worth knowing: the tighter your stops sit to the noise, the
sooner a comparison will diverge, because a few seconds of fill difference is
enough to flip a trade red or green right at a rail. A strategy with more room
between its triggers and its exits will stay in step much longer.

## When your journal proves a trade happened, the replay looks harder (2026-08-04)

You asked why the replay shouldn't accept an entry when the price crossed your
trigger *inside* a bar, given that a real trade demonstrably happened there. It
should — on that bar, and only in a fidelity comparison.

A plain backtest has no way to know a trade happened, so judging entries on a
bar's high would just make it more permissive: it would take every spike your
engine's once-a-minute look would have missed, and each invented trade then eats
a position slot and cash that later trades don't have. Ordinary backtests are
unchanged.

A fidelity comparison is different — your journal is proof. So on the exact bar
you filled on, the replay now re-asks the same rules using that bar's high, and
pays the high if it gets in (for a buy the high is the worst price in the bar, so
it can't flatter itself). Every such entry is labelled, the way seeded symbols
are: a comparison that quietly helps itself is worth less than one that admits
what it did.

**One thing worth knowing: this changes nothing at 1-minute bars, and that's
correct.** The replay already flattens each minute bar to a single price on
purpose, because your engine also gets exactly one look per minute — a price
touched at 10:07:20 and gone by 10:07:40 was never available to either of you.
So at that resolution both are equally blind, and a missed entry there is a real
difference rather than a sampling one. The report now says which of the two
situations you're in instead of offering the same excuse either way.

## Why a missed buy might just be the bar size (2026-08-04)

Two changes, both about not making you guess which mismatches are real.

**An exit is only judged when the two sides opened the same trade.** Six rows on
the crypto report compared your exit against a replay position bought at a
completely different moment — SOL's against one the replay didn't buy until five
hours *after* you had already sold. A trailing stop trails from the entry price,
so positions opened hours apart carry different stop levels and are simply
different trades. Those now say so instead of reporting "the replay never sold",
which was the entry difference showing up a second time wearing an exit's
clothes. Exits on trades that DID line up are untouched.

**And a missed buy now names the bar size.** The simulator is asymmetric on
purpose: exits are checked against each bar's high and low, so a stop breached
mid-bar fires — but entries are judged on the bar's CLOSE alone. A move that
appeared and vanished inside a single bar is therefore invisible to a replayed
entry, while your engine, looking every sixty seconds, could act on it. That
reads as "the replay was watching and passed", which sends you hunting for an
entry-rule bug that isn't there.

The verdict is unchanged — the trade really wasn't reproduced — but the row now
tells you the replay's bars were 15 minutes (or one) and that this can only
affect entries, never exits. Judging entries on the bar's high instead would make
the replay invent trades on wicks, which is a worse error than the one being
explained.

## The backtester never rotated a position out (2026-08-04)

The biggest one, and it reaches well past the fidelity page.

"Basic FAANGs and friends" sells a holding when it drops out of the top 5 by
relative strength — that is the whole idea of a rotation strategy, and on 4
August it rotated SPY three times in thirty-five minutes. The backtester bought
SPY once and held it to the end, because **it has no rotation rule at all**. The
setting existed in the strategy form and in the live engine and nowhere in the
simulator.

So every backtest and every optimizer run on a rotation strategy has been
simulating something that takes your entries and then holds until a stop or a
target — which is a different strategy from the one you are running. If you have
tuned a rotation strategy against backtest results, those results were answering
the wrong question, and re-running them now is worth the time.

The replay now rotates exactly as the engine does: rank the pool, sell anything
no longer in the top N, and — importantly — hold everything if the ranking cannot
be produced at all, because an empty ranking means missing data and selling the
whole book on a data gap is the worst possible reading of it.

Strategies without the rotation setting are completely unaffected.

## Two minutes is not a finding (2026-08-04)

Yesterday's timing check drew its line at two minutes, and real trades landed on
both sides of it: an XRP pair 118 seconds apart read "match" while an ADA pair
129 seconds apart read "timing differs". Two rows nobody could tell apart, given
opposite verdicts by three seconds.

The line is now five minutes. The reason the short gaps are noisy is that your
`entry_at` is the moment an order FILLED while the replay's is a bar CLOSE — with
a sixty-second polling cycle at an unrecorded phase and an order delay in
between, none of which the replay models. Below five minutes the two are
describing the same decision; the gaps worth reading were eighteen minutes,
fifty-one minutes, two hours and thirteen hours, and crying wolf at two minutes
buries them.

**And a repeat buy is no longer called a missed signal.** Strategy 25 bought SPY,
rotated out on ranking, bought straight back in, three times in thirty-five
minutes — while the replay bought once and held throughout. Each of those
re-entries was reported as "the replay was watching this symbol and passed — this
is the kind that points at a real bug", at moments when the replay was holding
SPY and could not buy it again by construction. Those now say what they are: a
difference in when the two SOLD, not in what they saw.

## Two trades in a day were being compared against the wrong one (2026-08-04)

The crypto report's most alarming row said you stopped out of AVAX at a 1.13%
loss while the replay took a 5.15% profit — the same coin, the same day, opposite
outcomes. It was a near-perfect agreement described backwards.

The replay traded AVAX twice that day: once at 00:38 which it sold for a profit,
and again at 01:40 which it stopped out of at −1.04%. You traded it once, at
01:42 — two minutes after the replay's second buy, at the same price to a tenth
of a cent, and you stopped out on the same rule for almost the same loss. The
comparison paired your trade against the replay's FIRST one, because a symbol and
a day resolved to whichever trade came first rather than to the nearest.

Worse, the leftover disappeared. The replay's 00:38 buy is a trade it took and
you did not — the definition of an invented one — and it was shown nowhere. So
the report was inventing a disagreement and hiding a real finding at the same
time.

Trades on the same name and day are now matched up one-to-one, closest in time
first, and whatever is left over is reported as a genuine miss or a genuine
invention. A crypto day is twenty-four hours, so trading a coin twice inside one
is ordinary rather than exotic — this was not a rare corner.

## A "match" thirteen hours apart is no longer called a match (2026-08-04)

With the crypto comparison finally running, "Crypto - many movements" showed
thirteen matches — and three of them were the same trade taken most of a day
apart. SOL bought live at 00:57 and by the replay at 13:55; AAVE bought by the
replay fifteen hours BEFORE you did. Each read as the same green "match" as an
XRP fill the two sides made two minutes apart.

Trades are paired by symbol and DAY, deliberately: a fill at 14:03 and a 14:00
bar are the same decision, and demanding identical timestamps would report every
trade as a mismatch. But a crypto day is twenty-four hours long, so that pairing
was quietly covering gaps of half a day — and the match rate at the top of the
page is the number people read.

A matched buy now reads "timing differs" and says how far apart the two were,
when the gap is larger than the replay's own resolution can explain. The
allowance is worked out rather than picked: the replay acts when a bar closes and
the live engine looks every sixty seconds from an offset nothing records, so one
bar plus one poll is the difference that exists for reasons which are not
disagreements. On daily bars that allowance is a whole day, so a daily entry —
which carries a bar stamp rather than a fill time — is never flagged. If the
resolution is unknown, nothing is flagged at all.

They still count as matches, because they are the same decision. The count is
reported alongside the match rate so you can see how much of it is built on
trades that happened hours apart.

## The scanner cache was built for settings nobody was running (2026-08-04)

"Crypto - many movements" could not be compared at all — every stretch after
2 August came back "the replay of the stretch this falls in did not run: no
cached crypto movers yet". That message was true and the cache was not empty:
1,125 rows across 315 days.

What was missing was the recent days themselves. A scanner strategy's replay
rebuilds each day's eligible coins from a cached list of that day's movers, and
the nightly sweep was writing that list using the built-in DEFAULT scanner
thresholds rather than yours. Your scanner accepts a coin that moved 0% on
$3,000 of volume; the sweep only recorded one that moved at least 1% on $25,000.
On a quiet day nothing qualified, so nothing was written, and a comparison
covering that day had no universe to work from.

The sweep now writes with your configured thresholds. This mattered more than it
looks: the replay re-applies your current settings when it READS the cache — on
purpose, so a name you have since excluded can't sneak into a backtest — and
that only works while the cache holds at least everything your scanner would
accept. Anything filtered out on the way in is gone for good.

Days already written keep whatever thresholds were in force at the time. The
sweep re-ranks the last five days each run, so recent history repairs itself;
older days need a rebuild from Settings → Historical bar cache.

## The replay could trade at the closing bell; the engine cannot (2026-08-04)

With the position-cap fault fixed, the comparison on "Basic FAANGs and friends"
matched MSFT, AMZN and SPY — and turned up one trade the replay had invented:
NFLX at 16:00 on 3 August.

The obvious explanation was an after-hours price spike, and it was wrong. NFLX
was above the entry threshold from the 09:30 opening bar and never fell below
it. What the replay's own log showed was that it looked at NFLX exactly once all
day: the strategy ranks its ten names and only evaluates the best five on any
bar, and NFLX only reached the top five on the closing print.

That print is the one bar the live engine can never act on. It checks the
broker's clock every cycle and will not open a stock position while the market
is shut, and at 16:00:00 it is shut. The replay had no such check — so it got
one extra decision point every single day that real trading never has, and it
spent it. Stock entries are now refused outside 09:30–16:00 New York, matching
live. Crypto is untouched: it never closes.

Two things deliberately left: exits are not gated yet (live skips those when the
market is shut too, so a stop hit on the closing print should wait for the next
open), and half-days are not modelled, because only the broker's calendar knows
about them.

## Refused orders were being counted as open positions (2026-08-04)

This is why "Basic FAANGs and friends" could not be compared, and it had nothing
to do with anything fixed earlier today.

To judge your strategy fairly the replay is told what the rest of the account was
holding, so it hits the same account-wide limits the live engine did. That list
was built from every journal row that had an entry time and no exit time — on
the assumption that an order which never filled could not have an entry time.

It can. Your journal held **4,612 refused orders carrying one**, and 4,492 of
them overlapped, against a position cap of 50. So the replay believed the account
was full at every moment of the window and refused every candidate before it
ever looked at the entry rules — which is why it took no trades at all, and why
all three real trades came back as "the replay missed it". The replay never got
to have an opinion about them.

Nothing needs cleaning up in your data: the fault was in the question being
asked, not in what the journal recorded. Every comparison run since that filter
was removed was affected, so past reports on any strategy are worth re-running.

## The replay opened after the trade it was grading (2026-08-04)

Strategy 25 kept reporting three real trades as "the replay missed it", and the
reason was not resolution at all. Two separate faults, both about *when* the
replay was allowed to start.

**A settings change cut the window mid-bar.** The comparison splits the window at
each edit so every stretch is replayed with the settings that were live at the
time. That edit landed at 13:58:05 and MSFT filled at 13:58:58 — the same minute.
The stretch after the edit began at 13:58:05, five seconds *inside* that minute's
bar, and a replay can only act on a bar that begins at or after its start. The
bar both MSFT and AMZN entered on was out of reach before the bar size was even
chosen, so no amount of finer resolution could have found them. Stretches now
open at the start of the bar their edit fell in — except on daily bars, where
that correction would hand the replay a whole morning under settings that were
not yet in force, which is worse than the problem.

**And the replay started at the first trade rather than at go-live.** The rule is
meant to be "the engine could not act before it was switched on" — a backtest
must not run from the morning when the strategy went live at 3pm. It was
anchored to the first *fill* instead, which is the same idea taken much too far:
a strategy switched on at 23:06 that first traded at 09:58 the next morning had
its replay opened eleven hours late, on the very bar of the trade it was being
judged against, with none of the run-up the engine had. It now opens where the
engine went live, falling back to the first trade only when the switch-on moment
was never recorded.

Neither fault shows up in a unit test — both live in the wiring between splitting
the window and running the replay — so the tests for them go through the
comparison endpoint end to end.

## The overnight comparison keeps its minute bars (2026-08-04)

Yesterday's fix cut a long comparison into day-sized pieces so the stretches
holding your trades could keep 1-minute bars. It worked, and then the comparison
threw the pieces away and replayed the whole window in one go — because the
decision to replay piece by piece was tied to whether the *strategy* had been
edited during the window, and "Basic FAANGs and friends" had not been. So the
same three trades came back as "the replay missed it" the next morning, and it
came back fast, because nothing extra ever ran. The pieces are now replayed.

Three things came out of testing that against the real endpoint for the first
time:

**Every piece was sharing one list of trades.** Filing a trade under one piece
filed it under all of them, so each piece was handed the whole window's trades
and each reported the window's total as its own.

**A daily-bar strategy is no longer cut up.** Cutting a month-long comparison
into 24-hour pieces does not sharpen a strategy that trades on daily bars, it
converts it onto intraday bars it has no signals for — and every one of its
trades then comes back missed.

**And the cutting stops after a fortnight of trading days.** Each piece is a
separate replay with its own download, so a strategy that has traded every day
since May would have set off ninety of them on one click. The most recent
fourteen keep their minute bars; the older trades are still compared, on coarser
bars, and the report now says how many — a "missed" verdict over there is a
resolution difference until something rules it out.

**A stretch that failed to replay no longer masquerades as one that passed.**
When a stretch cannot be replayed, the comparison records the failure and
carries on, which is right. But the trades made inside it were still being
reported as "the replay was watching this symbol and passed — this is the kind
that points at a real bug", which is the strongest thing this page can say and
was being said about a window nothing had run over. Those now read *not
compared*, and any stretch that failed is named at the top of the report even if
no trade was made in it.

## The replay now hits every safety rail the engine hits (2026-08-04)

The last few gaps between "what the backtester was allowed to do" and "what the
engine was actually allowed to do" are closed. All of them made the replay
*freer* than live, and a replay that is freer than live buys things live refused
— which the fidelity page then reported as trades the backtester invented.

**The daily trade limit and the daily-loss kill switch are account-wide.** Live
counts every strategy's trades against your "max trades per day", and adds up
every strategy's realised profit and loss for the day before deciding whether to
stop trading. A replay of one strategy only ever counted its own, so it carried
most of a fresh daily budget the account did not have. It is now told what the
rest of the account did, so it stops where live stopped. A winning trade
elsewhere still buys headroom back, exactly as it does live.

**Both of those reset at midnight New York — for crypto too.** The engine has
always rolled its daily counters over at the start of the US trading day. The
replay rolled a crypto book over at midnight UTC, four or five hours earlier, so
for the one asset class that trades straight through both moments the two
systems handed out fresh trade budgets at different times. An evening crypto
trade is now on the same day for both.

**Symbols the engine had benched are benched for the replay.** After three
orders in a row fail to fill, the engine puts a symbol away for an hour, then
two, then four. The replay fills every order by construction, so it never knew
about any of that and happily bought symbols live had given up on. It now
inherits that history.

**And stablecoins are refused in backtests, not just live.** The scanner learned
to skip USDC, USDT and friends on 2 August — a token pegged to a dollar cannot
trend. That skip never reached the historical mover list backtests read from, so
every replay and every optimizer run could still buy a dollar with a dollar.
Names on your own watchlist, basket or symbol list are untouched: that is your
choice to make.

The fidelity report's "what we could not reproduce" list has been rewritten to
match. It now names only what remains — the replay fills every order at the bar
close, and its prices are modelled rather than replayed — because a stale caveat
is worse than none: it tells you to discount a difference that has already gone.

## The replay now obeys the same four rails the engine does (2026-08-04)

The last of the safety rails a comparison could not reproduce. Each one made the
replay freer than the engine, and a freer replay buys things you didn't — which
the report then blamed on the backtester.

**It now counts the whole account's trades for the day, and the whole account's
losses.** The daily trade limit and the daily-loss kill switch are account-wide
in the engine — every strategy's entries count against one budget — while the
replay counted only its own. Both are now reconstructed from your trade history.
Another strategy's winning day genuinely buys headroom back, so the realised
figure is carried signed rather than clamped per strategy, exactly as the engine
clamps it once at the end.

**The daily rails now reset at New York midnight, not UTC midnight.** The engine
has no separate crypto rule here — deliberately, because a UTC reset would hand a
round-the-clock book a fresh budget in the middle of its session. The replay was
resetting on the UTC day for crypto, so the trade limit and the kill switch fired
four or five hours away from where they really did.

**Note this changes crypto backtest results** where either daily rail bites
between midnight and about 5am UTC. Those runs were wrong before and are right
now, but a number you have written down may move. Stock backtests are unaffected.

**The non-fill cooldown is simulated at last.** When an order repeatedly fails to
fill, the engine benches that symbol for a while. The replay knew nothing about
it, so it happily bought names live had put in the corner. Simulating it needed
the rail checker to be given a clock instead of reading the wall clock — a change
two audits had flagged and skipped because it straddled the live engine and the
simulator. The engine's own behaviour is untouched: it passes the same clock it
used to read for itself.

A side effect worth knowing: a stock inside its 24-hour cooldown used to be
reported as a wash-sale block, because that guard answered first. It now says
cooldown, which is what the engine says.

**And the replay stops trading stablecoins.** The engine refuses USDC and USDT as
momentum candidates; the cached movers the replay reads from never learned that,
so every replay and optimizer run could still trade them. The skip now applies
when the cache is read as well as when it is written — every cache on disk was
built before the rule existed, and nothing would have told you to rebuild it. A
stablecoin you deliberately pinned to a watchlist or basket is still eligible.

## A strategy allowed to share a symbol was blocked anyway (2026-08-04)

Reported straight off a comparison: *"You bought MSFT. The replay did not."*

Yesterday's change told the replay what the rest of the account was holding, so
it would stop buying names the engine had refused. It went one step too far. A
strategy can be set to hold a symbol another strategy already holds — and when
that setting is on, the engine checks only that strategy's own positions. The
replay checked everybody's regardless, so it refused entries the engine had
allowed.

That turned one wrong verdict into its mirror image: trades the replay was said
to have *invented* became trades it was said to have *missed*. Both point at the
backtester, and neither was its fault.

The replay now relaxes exactly the rail the engine relaxes, and no more: the
account position cap, the exposure cap and the after-loss cooldown still count
every strategy, because those protect the account rather than the strategy.

## A crypto strategy could stop the engine trading, once a minute, silently (2026-08-04)

Found while building something else, and much more urgent than what it was found
during.

**If you had a crypto strategy ranked by 30-day return, relative strength or RSI
enabled, the engine's entire entry cycle crashed every minute** — not just that
strategy's. One variable inside the ranking code was quietly reusing the name of
the statistics library it needed a moment later, so the code ended up calling a
function on a piece of data instead. The resulting error was not the kind the
engine catches, so it escaped and took the whole evaluation with it: every
strategy, every symbol, that minute. Then again the next minute.

Nothing in the app would have shown you this. No trade is journalled by a cycle
that dies before it decides anything, so the symptom is simply that the engine
stops buying — with a full, healthy-looking watchlist and no error anywhere you
would look. Stock strategies never touched the path, which is why it survived.

Renamed, along with the two sibling routines carrying the same trap, and pinned
with a regression test.

## The engine now writes down when it looked (2026-08-04)

Working towards a fidelity comparison that matches on positions rather than
prices, one gap turned out to be pure missing information rather than physics.

The engine evaluates on a 60-second timer that starts whenever it last restarted,
so its looks land at some arbitrary second past the minute. A replay evaluates on
the minute. Nothing had ever recorded which second live was actually sampling, so
the comparison had to quote that gap as an irreducible floor. It isn't one.

Every decision the engine journals — a buy, a rail rejection, an order that never
filled, an exit — now records the instant the market data it acted on arrived,
and the price it saw at that instant. That price is deliberately not the fill
price: the fill carries slippage and the fill is not what the decision was made
on. For a rejected candidate no price was recorded at all before, which was
precisely the case hardest to argue about.

Older trades honestly show "unknown" rather than being handed a made-up time, and
so do the few rows written by paths that genuinely do not know.

## The replay now knows what the rest of the account was holding (2026-08-04)

Towards a comparison that matches on **positions**, not prices.

When QT decides whether to buy something, three of the checks are about the
whole account rather than one strategy: how many positions are open in total,
how much is at risk in total, and whether *any* strategy already holds that
symbol — the rejection even says "position already open for this symbol (any
strategy)". A replay simulates one strategy in isolation, so it answered all
three with that strategy's own numbers.

**That made the replay freer than the engine.** It bought names the engine had
refused, and the comparison then filed those against the backtester as trades it
had invented — a fault report pointing at the wrong thing.

The comparison now reconstructs, from your own trade history, the positions the
account was holding across the window: every other strategy's, and this
strategy's own positions that were already open before the window began (the
replay starts flat, so the already-open rail could never fire for those). Those
holdings count toward the position cap, the exposure cap and the already-open
check, exactly as they do live.

They raise the account's equity as well as its exposure, which matters: the
no-leverage cap is measured against equity, so counting other strategies'
positions without their value would have invented a limit the engine never hit —
swapping one false verdict for another.

The report now lists what it seeds as well as what it still cannot, and the two
lists are kept in step. Three things remain genuinely unseedable and all push the
same way: the non-fill cooldown, the account-wide daily trade limit, and the
daily-loss kill switch.

None of this touches an ordinary backtest, which has no account history to
reconstruct and replays exactly as before.

## The backtest was testing a different MACD from the one live trades (2026-08-04)

This is the answer to why a replay entered AMZN twenty-five minutes after the
engine did, and it is the most consequential thing found in this whole sweep.

**The live engine always computes MACD from completed DAILY closes. An intraday
backtest of a strategy that also uses the VWAP rule was computing it from its own
bars** — so a 1-minute replay ran a *1-minute MACD*. Same name, different signal:
a daily MACD crosses when a day turns, a minute MACD when a minute does. On 3
August the engine bought AMZN at 14:01 on a bullish daily MACD while the replay
sat through 74 bars of "MACD not bullish" and entered at 14:26 when the minute
MACD finally crossed.

The cause was a single word. The check deciding whether to fetch daily history
stands down the moment the VWAP rule is switched on, treating VWAP-plus-MACD as a
misconfigured strategy. It isn't — live runs that combination perfectly happily,
taking VWAP from the intraday tape and MACD from daily closes. But standing down
meant no daily bars were fetched, and MACD quietly fell back to whatever bars the
replay happened to be using.

**Any intraday backtest of such a strategy was therefore testing a rule the live
engine does not run**, which is also why the same strategy over the same window
produced a different basket at different bar sizes — 15-minute bars bought NFLX,
1-minute bars bought NVDA. Those runs were not comparable to each other, let alone
to live.

Two changes:

**The daily series is now fetched whenever a strategy uses MACD, RSI or ATR on an
intraday replay**, regardless of VWAP — so the indicators are computed the way
live computes them.

**And every result now states which bars its indicators came from.** If they came
from the replay's own bars rather than daily ones, it says so plainly and says
that the timings are not comparable to live. The fidelity report shows the worst
case across a split comparison, because one stretch falling back is enough to make
the whole comparison suspect. Strategies using none of those indicators get no
such note at all.

If you have tuned an intraday strategy that uses both VWAP and MACD, its past
backtest numbers were measuring the wrong signal and are worth re-running.

## The replay can now show its working, bar by bar (2026-08-04)

Chasing why the engine bought AMZN at 14:01 while the replay waited until 14:26,
every named entry condition checked out at both instants — the day-gain was
4.99% against a 1.3% minimum, and the two sides' VWAPs agreed to within four
cents. The backtest's own diagnosis said `entry_ok_but_rail_blocked: 438`: a
safety rail refused 438 candidates across the session, and named neither the rail
nor the bars.

That number cannot answer the question by construction. It totals a whole session
into one integer, and the question is *which minute the verdict changed on*.

The backtester has always been able to log its per-candidate reasoning, but only
to the container log, behind an environment variable — useful when a scheduled
run misbehaves overnight, useless when you are holding a specific disagreement.
A backtest can now be asked to return that reasoning on the response instead: one
line per candidate per bar, carrying the bar's own timestamp, the day-gain, the
MACD state and the exact verdict, including the name of any rail that refused it.

Nothing in the app switches this on and no ordinary backtest carries it — it is
off unless asked for. Long runs are capped, and the response says how many lines
there were before the cap, because a log that silently stops reads as though the
last line were the last decision.

## A split comparison was showing you the quiet half's arithmetic (2026-08-04)

Chasing a number that did not add up: your FAANG comparison reported that the
replay had ranked 261 symbol-bars, cut 116 and found 29 unrankable. Replaying the
same window straight through the Backtest page evaluated **5,106** — twelve times
as many.

When you edit a strategy mid-window, the comparison splits into stretches and
replays each one under the configuration that was live at the time. The ranking
counters were being taken from the **first** stretch and printed as though they
described the whole comparison. In your case the first stretch was the quiet
overnight one, so the report showed you the arithmetic of the half where nothing
happened, while the half that took all five trades had its counters thrown away.

They are now added up across every stretch. Where the stretches genuinely
disagree — a different shortlist size either side of your edit, say — the report
says nothing rather than picking one, and it flags that a symbol listed as never
rankable may have ranked perfectly well in the other stretch.

This is the same fault as the one fixed earlier tonight, where a "why nothing
traded" explanation was taken from one stretch and stamped across the report. It
survived that pass because it was spelled differently.

## The optimizer was searching fee-free, and a crypto portfolio could see tomorrow (2026-08-04)

**An all-crypto portfolio backtest was reading the future.** Its MACD, RSI and
ATR filed each day by New York time while its bars were filed by UTC. A crypto
day opens at midnight UTC, which New York files under the *previous* day — so an
intraday bar at 2am was scored using a daily close twenty-two hours ahead of
itself. Reproduced deliberately: twenty losing days followed by one big up day,
and the replay bought at 2am quoting an RSI that only exists if you can see the
end of that day. Live could only ever have seen a flat zero. The single-strategy
backtest never had this; only the portfolio path did.

**The optimizer paid no commission.** Every search scored its candidates
fee-free, while the Backtest page charges 0.25% a side on crypto — so the
optimizer preferred busier settings that trade more often, handed you a winner,
and then the Backtest page scored that same winner worse on the very same window.
The two tools disagreed by construction. The optimizer now pays what the
backtest charges.

**A portfolio backtest had no fee model at all** — no setting, no total, and so
no caveat on screen. An all-crypto portfolio result was silently gross. It is now
charged per asset class rather than by one blended number, because a portfolio is
the one replay that can hold both, and it reports the dollars it took. While
adding it: commission was only being counted when a position closed, so anything
still open at the end of the window reported zero fees on money already spent.

**The optimizer skipped the first day of every search.** It never got the
warm-up the backtest received a few days ago, so day one had no history to judge
against — and its scanner replay went further and actually *traded* the warm-up
days it was only supposed to measure against.

**A search could report "no trades" when the truth was "not enough history to
rank".** Relative strength is a two-hundred-day average; give it a hundred and
fifty days and every symbol is unrankable on every bar, the shortlist comes out
empty every time, and nothing trades. The report said ranking had been applied
and raised no warning, which reads on screen as "your rules never fire". It now
says when a pool — or an individual symbol — can never be ranked at all.

**And the fidelity report's "rails seeded" list was just echoing the request.**
It repeated back the cooldowns we asked for rather than the ones the replay
actually loaded, so a version that accepted them and ignored them would have
looked identical. It now comes from the rail state the replay really used.

## Seven things the fidelity screen was showing wrong (2026-08-04)

Rendered, not read. Six defects plus one found by deliberately looking at a
report where nothing had happened.

**The fidelity form's two dropdowns were each 1526px wide, stacked.** The panel
asked for a layout class that no stylesheet has ever defined, so the browser fell
back to plain blocks and the selects stretched the full width of the card. This
arrived with the move to its own tab, and typechecked perfectly — a class name
that does not exist is not an error, just silence.

**Every row of a daily-bar comparison was dated a day early.** On daily bars the
server has no clock to send, so it sends a bare date. The page treated that as an
instant, which means UTC midnight, which in New York is the previous evening —
so 29 July displayed as 28 July. The file already had a function written to
prevent exactly this; the new row simply used the wrong one.

**A trade and its replay falling on different days read backwards.** A row where
you traded at 03:40 and the replay at 22:50 the same UTC day printed *"the replay
was 23:40 vs 18:50"* — which reads as five hours earlier when it was nineteen
hours later, and disagreed with the date in its own row. Two bare clock times
cannot express a day boundary. The timeline now says the day when the days
differ.

**A report where neither side traded warned you twice that it was meaningless,
directly above its own conclusion that the two sides agreed.** Both warnings were
written for the case where the backtest stayed silent while you traded; neither
applies when nothing happened on either side.

**The best row in an optimizer result was never actually marked.** The highlight
was scoped to a table the optimizer does not use, so the winning result, the
winning basket, and the edits in a fidelity timeline all asked to be marked and
got nothing.

**Filtering the journal down to nothing claimed the engine had never done
anything.** The new filters run on the server, so no matches is a real answer —
but the empty card still read "Nothing yet", which looks like a broken install.
It now says the filters are hiding everything, and offers to clear them.

**And the universe scrollbar you flagged was only fixed above about 1280px.** The
height limit had been measured at one window size. Fifty symbols need 188px of
room at laptop width and were being clipped to 176px — a scrollbar for twelve
pixels, which is precisely what that fix was supposed to remove. Measured across
the range this time.

## The fidelity report was overstating what it had actually checked (2026-08-04)

The comparison exists to tell you whether the backtester can be trusted, so it
has to be harder on itself than on anything else. An audit of its own honesty
found six places where it claimed more than it had established.

**It printed an explanation for why the backtest took no trades, on a run that
took five.** When a comparison is split into stretches — because you changed the
strategy mid-window — the explanation was taken from whichever stretch had the
most real trades, then stamped across the whole report. Your FAANG run hit this
exactly: the silent first stretch supplied the sentence, the second supplied the
trades. Each stretch now carries its own reason, and the report-level one appears
only when nothing traded at all.

**It offered a spread setting it had already admitted it could not support.** Two
compared fills produced *"use 0.3345% as the spread cost in future backtests"* —
a number you would paste into a setting that then biases every backtest the app
runs, derived from a sample the tool itself labelled insufficient. The
measurement is still shown, because observing it is honest; the recommendation is
withheld until there are enough fills, and says why.

**It scored positions nobody had sold as an exit-day disagreement.** A report
where every matched trade was still open read "0% exit-day agreement" — the
harshest verdict available, reached without comparing anything. Those are now
counted separately as still-open.

**It claimed two exits agreed on their reason when only one side had recorded
one.** The fallback text asserted agreement that nothing established.

**It showed a stock strategy 29 cooled-off symbols, eleven of them crypto pairs**
it would never look at. The cooldown really is account-wide — that part was
right, and narrowing it would have been wrong — but the list is now scoped to
symbols the replay could actually be blocked on, with a count of the rest.

**And it did not say which rails it cannot reproduce.** Four account-wide limits
were evaluated as though they applied to one strategy only: other strategies'
positions in the same symbol, the account position and exposure caps, the daily
trade limit, and the daily-loss kill switch. All four push the same way — they
make the replay freer than reality. They are now named in the report, alongside
a count of same-symbol same-day trades, which the comparison collapses into one.

Symbol-bars the replay could not rank now say what became of them: they are
dropped before the top-N cut, so they shrink the pool rather than sneak past it,
and they are already counted inside the "cut" figure rather than in addition
to it.

## The fee Alpaca takes in coin was jamming your crypto stop-losses (2026-08-04)

An audit of the live order path — the code that actually places and closes real
orders — found four faults in how QT sells. The first one costs money.

**Alpaca charges its crypto commission in the coin, so slightly less of it lands
than you bought.** You order 2.1322 and 2.12687 arrives. QT wrote the order's
quantity into the journal, so every exit asked to sell about 0.25% more coin
than the account actually held. Alpaca refuses an oversell outright. The trade
stayed open and the next tick tried the same impossible order again — on a coin
that was falling, which is precisely why the stop-loss was firing.

A reconciliation job fixes the quantity, but it runs every fifteen minutes while
exits run every sixty seconds. **That left a window of up to a quarter of an hour
in which a crypto stop-loss simply could not execute.** Exits now ask the broker
what it really holds before sizing the sell.

**An exit that only partly filled was thrown away.** A comment in the code
explained that this could not happen to exits — the reasoning was wrong, and a
resting order part-fills just as readily as the immediate kind. The sold portion
was ignored, so the journal went on claiming coins that were gone, and every
later cycle oversold. The remainder is now taken up properly.

**An exit that filled during cancellation was recorded as a miss.** Entries have
handled this since the RENDER incident; exits never learned it, and would leave
the journal insisting you held something the broker had already sold.

**A sell too small to be legal was retried forever.** A part-filled entry can
leave a dollar of coin behind, below Alpaca's minimum order size — so it can
never be sold, and resubmitting it is not a retry but a loop. QT now reports it
once and leaves the position alone for you to flatten. Separately, a sell that
keeps failing for any other reason now raises an alert after five attempts
rather than failing quietly; it keeps trying, because abandoning a real position
would be worse.

Two more, found in the safety rails:

**"Cooldown after a loss" was blaming the wrong strategy.** The rail is
account-wide by design — a loss on a symbol benches that symbol everywhere, to
stop several strategies piling into the same falling thing. But the message did
not say so, so it appeared on strategies that had never once traded the symbol
and read as though they had just lost on it. It now names the strategy whose
loss caused the block, and says the block is account-wide.

**A shadow-mode loss could trigger the wash-sale guard.** Shadow strategies place
no orders, so their "losses" are sales that never happened — yet they could block
real paper entries on that symbol for thirty-one days. That query was the only
one of its kind missing a mode filter.

And a smaller one you had noticed yourself: **a blocked candidate wrote an
identical journal row every sixty seconds.** One strategy produced 353 such rows
in under an hour, burying everything else. QT now records the rail when it
*changes*, refreshed hourly, so a long block still shows up without flooding the
page you read.

## Two clocks in one row, four hours apart (2026-08-03)

A line in the fidelity log read:

> **2026-08-03 10:01** · AMZN · bought · match · *"Both bought AMZN — the replay
> was 14:01 vs 14:26."*

Same event, same row, two different times. The "When" column is converted to the
timezone you chose; the sentence beside it was carrying a clock cut straight out
of the raw UTC timestamp, four hours away.

The server cannot format a time of day, because it does not know which zone the
page is being read in — that is what the display-timezone setting is for, and
this was the last place ignoring it. The comparison now sends the two instants
untouched and the page formats them with the same converter it uses for the
column, so the two clocks in a row cannot disagree again.

What that row was telling you is real and worth reading now that the numbers
line up: you bought AMZN at 10:01 and the replay bought it at 10:26.

## A blank Dashboard, and five other things you should not have had to find (2026-08-03)

An audit that could actually render the app — rather than read the stylesheet and
hope — turned up six defects. The first one matters far more than the rest.

**The Dashboard went completely blank whenever a position had no entry price
yet.** A position that has been ordered but not filled has a size and no price,
and the table called `.toFixed()` on it without checking. That throws, React
unmounts the page, and you get white. It type-checked cleanly because the
frontend declared the field as always-present while the server has always
allowed it to be empty — the type was wrong, so the compiler was checking a
fiction. Both places that printed it now show a dash instead.

**The Journal toolbar pushed the page sideways on a narrow window.** Below about
1165px the filter row could not fit — it does not wrap — so the page grew a
horizontal scrollbar and the "Trade journal" heading was crushed to three
letters wide. Adding the symbol and strategy filters this morning is what made
it reachable. Toolbars wrap now.

**Loss figures failed the contrast standard exactly while you hovered them.**
The new row highlight lightened the background just enough to push red P&L below
the legibility threshold — while you were pointing at the row to read it. Losses
now use a lighter red that passes both at rest and hovered. Borders, badges and
danger buttons keep the original colour.

**The strategy notes box had become the widest control in the app** — 1528px on
a wide screen, against 272px for everything else — after form cards lost their
width cap earlier today. It is bounded again.

Also: the three new "how this works" toggles on the Optimizer were wearing
Chrome's default grey triangle instead of the app's own arrow, the basket chip
list could still turn into a scrollbox at ordinary widths, and two dead style
rules were removed along with three stacked comments that argued for rules which
no longer existed.

## The backtest universe list stops scrolling in a little box (2026-08-03)

Capping the width of grid columns — which stopped form fields spreading across a
wide card — also squeezed the Backtest page's strategy column to about 270px.
Two dozen symbols that used to sit in three comfortable rows wrapped into eight,
and hit a height limit that had been in that list all along without ever being
reached. The result looked like a new scrollbox; nothing about the list had
changed except the room it was given.

The cap is for grids of input fields. The strategy column is a content pane with
a universe in it, so it takes the width again.

## Prose fills its card, and the forms fill the page (2026-08-03)

Explanatory text was wrapping into a narrow ribbon with most of the row empty
beside it — the Optimizer's opening paragraph, the notes about sleeve size and
combination counts, the basket-sweep introduction. The form card also stopped
short of the window, leaving a strip of nothing down the right.

Both were the same instinct applied twice: bound the card, bound the text. That
instinct existed for a real reason — the field grid used stretching tracks, so a
wider card pushed "Spread cost per side" most of a screen away from "History
(days)". Capping the grid's tracks fixed that at the source, which means neither
cap was buying anything any more. Extra width now becomes more columns and
gutter *inside* the card rather than dead space beside it.

So prose runs the full width of its card, and the card runs the full width of
the page. Long lines are the lesser evil against a third of the card sitting
empty, and the genuinely long teaching passages are already behind "how this
works" toggles, so what stays inline is short.

## Journal layout: a filter bar that fits, a footnote that doesn't hide (2026-08-03)

The strategy filter added earlier today stretched the journal's toolbar across
the whole window. A dropdown sizes itself to its widest option, and strategy
names run long — one of them is "crypto - intraday scalper good tester v2 with
ATR (search draft)". It is capped now, and long names truncate in the closed
control while the open list still shows each in full.

And the broker-fee note under the table was wrapping to three short lines in the
bottom-left of a very wide card, reading as something left behind rather than
something written. That note is a footnote about the table above it, not a
paragraph to settle into, so it now runs wider. Teaching prose elsewhere keeps
its narrower measure.

## The backtester now makes the same top-N cut the engine does (2026-08-03)

A ranked strategy — any basket, or a watchlist with ranking switched on — has
its pool ranked and trimmed to the top N on every cycle by the live engine. The
backtester did not rank at all. It evaluated every symbol it was handed.

So every backtest and every optimizer run of a ranked strategy quietly drew from
a wider pool than live ever would: more candidates, more trades, more chances to
stumble into a winner. It was found because a fidelity comparison kept reporting
trades "the replay invented" — BAT, YFI and AVAX — and all three turned out to
rank #13, #17 and #19 of 24 in a strategy that only ever looks at its top 10.

The replay now ranks on every bar, as the engine does on every cycle, and offers
candidates strongest-first so a position cap bites from the bottom of the list.
Rankings that read daily bars — relative strength, RS vs the S&P 500, 30-day
return, RSI — are computed from the same history live uses. And when the replay
cannot compute one it says so on screen rather than silently reverting to no
ranking, which is the bug this fixes wearing a disguise.

**Past optimizer results for ranked strategies are worth re-running.** They were
searched against that wider pool, and it does not merely shift the scores — a
wider pool disproportionately flatters permissive settings, so it can change
which configuration won.

## Filter the journal by symbol or strategy, and follow a row with your eye (2026-08-03)

The trade journal can now be narrowed to a single symbol or a single strategy,
alongside the outcome, asset-class, mode and account filters it already had.

Both filter on the server rather than in the browser, and that distinction
matters more than it sounds: the journal returns the most recent rows and stops.
Narrowing in the page would only search what had already been fetched, so "every
AAVE/USD trade" would quietly have meant "every AAVE/USD trade in the last 500
rows" — and with rejected candidates running to hundreds a day, that is a much
shorter history than it appears. The symbol box is free text with suggestions
rather than a dropdown, for the same reason: a dropdown could only offer symbols
from the rows already loaded, which excludes exactly the older ones you opened
the filter to find.

Hovering any row in any table — journal, holdings, ranking, last-run, backtest
results — now tints the whole line. Those rows are wide and mostly numeric: an
identifier at one end, the figure you want at the other, and nothing in between
to hold your eye on the line.

The tint layers over whatever a cell already has rather than replacing it, so
the expanded-detail row in the journal and the top-N styling in the ranking list
both survive being hovered. (The first attempt tinted the row with a palette
colour that turned out to be the same one the card behind it uses — visible in
the stylesheet, invisible on screen.)

## The fidelity comparison stops corrupting its own measurements (2026-08-03)

Four faults in the instrument itself, found while trying to establish that the
backtester can be trusted.

**A coin worth a hundredth of a cent was priced at nothing.** Every price was
rounded to four decimals on its way out of the backtest, so SHIB/USD near
$0.00001 became exactly zero. The comparison then read that zero as a fill 100%
below the real one and folded it into the slippage figure it suggests you type
into the backtest's spread setting. Prices now keep four decimals from a dollar
up — unchanged for every stock — and six significant figures below it. The
backtest's own profit and loss was never affected; it always computed from the
unrounded fill.

**The report now says which exit model produced its numbers.** The backtest has
said so since that model was introduced, but the fidelity report had not — which
was the wrong way round, since the fidelity report is the thing whose exit
numbers moved. A comparison split at strategy edits can honestly be a mixture of
both models, and now says so rather than picking one.

**The replay and the engine were reading a coin's "24-hour change" from two
different moments.** Live reads it off hourly bars, so its reference is the price
at the top of an hour between 23 and 24 hours back; the replay measured from
exactly 24 hours back, to the minute. On daily bars both pick the same price,
which is why it went unnoticed for so long. On the one-minute bars a fidelity
comparison uses they can be an hour apart — easily enough to push a coin either
side of a zero-percent entry gate. The replay was buying names the engine had
never seen a gain on, and the report was filing them as trades the backtest had
invented. The replay now measures from the same instant live does. **Live
trading is unchanged** — the replay was made to match the engine, not the other
way round.

**And some difference cannot be removed, so the report now says how much.** The
replay looks at the price when each minute closes; the live engine looks every
sixty seconds counted from whenever it last started, so it looks at :17 or :44
past the minute, and nothing records which. The two sample the market up to a
minute apart. That floor is now measured from the run's own bars and printed
beside the exit difference. Finer bars will not close it — one minute is the
finest available, and what is missing is the phase of a clock, not the
resolution of the tape.

## Exits are judged the way the engine actually sees them (2026-08-03)

The backtester judged every exit against the bar's intra-bar high and low, and
filled at the exact trigger level. That is the right model for a resting stop or
limit order — but QT places none. The live engine looks once every 60 seconds
and sells at market, so a price touched mid-bar and gone was never on offer to
it.

A comparison of a real strategy over two hours measured the cost: the replay's
exits came out **0.73% better than reality**, three of the four mismatches being
a take-profit just above the 1.2% threshold that live never got.

The replay now collapses each bar to what a 60-second look could have seen —
judging and filling on the close, exactly as the engine does — but only when the
bars are that size or finer. Coarser bars are deliberately untouched: a poller
took fifteen looks inside a 15-minute bar and hundreds inside a daily one, so a
backtest that ignored a stop breached for a quarter of an hour would be a worse
lie than the one being fixed. The crossover is the number of polls that fit in a
bar, not a tuning knob, and the bar size is measured from the data rather than
taken from the label.

Worth being precise about the direction: this was never simply flattering. The
same model also stopped the replay out on wicks the engine never sampled, and
because the stop is checked before the target, which way a strategy's wicks fall
decided the sign. This one flattered because its take-profit sat much closer
than its stop.

**Your optimizer results are unaffected.** The optimizer cannot request 1-minute
bars — it runs at 15 minutes or coarser, where nothing has changed. Only the
1-minute fidelity comparison and a hand-run 1-minute backtest behave
differently, so nothing needs re-running.

## Short fidelity windows are graded on 1-minute bars (2026-08-03)

The live engine decides every 60 seconds. The replay's finest bar was 15
minutes, so it was judging that engine at a fifteenth of its resolution — and
the damage doubled. A coin bought live at 13:18 fell between the replay's 13:15
and 13:30 bars, came back as a trade the replay *missed*, and because that left
a position slot free it caused a second, unrelated buy to be reported as a trade
the replay *invented*. One blind spot, two false verdicts.

Comparisons over a window of a day or less now use 1-minute bars, for crypto and
stocks alike. They are kept in their own cache tables for 30 days rather than
two years, and the download is budgeted so a comparison can never turn into an
unplanned sweep.

Stocks needed care, because the free IEX feed is genuinely sparse. Rather than
guess, the replay measures: it reads the minute data, and if that covers less of
the universe than the 15-minute cache already does, it quietly falls back. The
worst case for a thinly-traded stock is exactly today's behaviour, never worse —
and the report now names which resolution graded your trades.

Ordinary backtests are unchanged. A run over months is asking about behaviour in
general, which 15 minutes answers perfectly well; a window under a day is asking
about particular fills, which it cannot.

## The optimizer and the editor stop disagreeing about decimals (2026-08-03)

A search would finish, propose a stop-loss of 1.23%, and save it as a draft
quite happily — and then the strategy editor would refuse to save that same
strategy at all, insisting the number could only have one decimal place.

The editor was the one in the wrong, and not by a technicality: the backtester
and the live engine both use the full number, and a stop at 1.23% really does
sell on a day a stop at 1.20% would hold. The whole restriction turned out to be
a single `step="0.1"` on the number inputs — nothing in the backend ever asked
for tenths. It was also inconsistent with itself: **Save** was blocked while
**Save & backtest** quietly accepted the same value.

Inputs now take whatever precision the setting genuinely has, whole numbers stay
whole (MACD periods will still refuse 12.5), and the search no longer proposes
values below what the editor will accept — it was suggesting trailing stops of
0.29% that could never have been saved. Strategies you have already tuned open
and save unchanged; nothing has been rounded or rewritten behind your back.

## Backtest fidelity gets its own tab (2026-08-03)

It used to be a collapsed fold at the very foot of the Backtest page, on the
reasoning that "can I trust this?" only means something once there is a result
to ask it of. In practice it is run on its own rather than after a backtest, and
its report is longer than anything above it — so being last and collapsed made a
validation instrument read like a footnote. It is now the fourth tab, beside
Portfolio.

The Period box is gone, because it was never a choice. Every comparison runs
from the moment the strategy was switched on up to now, worked out from the
journal — replaying further back than the strategy existed scores every trade
the backtest takes there as one it invented, which says nothing about the
backtester. The page says that plainly instead of offering a control that only
had one sensible setting.

What is kept is the suggestion that appears *after* a report when a strategy was
edited repeatedly during the window: that one narrows the comparison to the
longest stretch you left alone. It is a response to a finding rather than a
setting, and it is the difference between measuring the backtester and measuring
your own edits.

## The replay now starts where the engine actually stood (2026-08-03)

When you compare a strategy's real trades against a replay of the same period,
the replay used to begin with a blank memory. Anything the account had recently
lost money on — and was therefore still refusing to buy for 24 hours — was
invisible to it. So the replay bought those things, and the report announced
that the backtester had invented a trade.

It was the opposite. The backtester was the only one telling the truth about
what it could see; the comparison simply hadn't told it what the live engine
knew. A real example from this morning: the replay bought ADA/USD and was
accused of imagining it was tradable, when in fact a different strategy had
taken a loss on ADA twelve hours earlier and the account-wide cooldown was still
running.

The comparison now hands the replay the same recent losses the live engine was
holding when the window opened — including losses taken by your *other*
strategies, because that rail is account-wide — and for stocks the longer
31-day wash-sale history as well. A loss inside the window still takes over from
the seeded one.

Ordinary backtests are deliberately untouched: a run over the last six months
has no real "before" to be honest about, and inventing one would be arbitrary.
The report also names which symbols it seeded, so the comparison cannot quietly
flatter itself into looking more accurate than it is.

## A position both sides still hold is not a sale (2026-08-03)

Three rows in one report read *"You sold AAVE/USD on None (); the replay held
until None (None)"*. Nobody had sold anything — both the live trade and the
replay were still holding. The check for "did they exit on the same day"
requires two real dates, so nothing-versus-nothing counted as a disagreement and
the row fell through to the wording for a timing difference.

There is nothing to compare until somebody sells, so the log now says nothing at
all until one of them does.

## Quiet crypto pairs are noted, not refused (2026-08-03)

The guard added yesterday refused to buy a crypto pair whose last trade was too
old, reasoning that a pair with no prints has nothing to fill an order against.
It is now an observation in the trade's reason and nothing more.

It was wrong twice over. On an ordinary Monday five of eight major pairs were
being turned away, DOGE/USD among them at three hours without a print — Alpaca's
crypto venue simply prints sparsely, even on the most heavily traded coins in
the world. And more fundamentally, Alpaca fills crypto against market-maker
**quotes**, not against recent trades, so the age of the last print was never
measuring the thing that decides whether an order fills. RENDER/USD happened to
have both dead at once, and one incident is not a rule.

What protects against a pair that genuinely cannot fill is the non-fill
cooldown, which acts on three real failures rather than on a guess — and now
that crypto buys are immediate-or-cancel, each of those failures costs nothing
but the attempt.

There is a quieter benefit too. Bar data carries no record of when a pair last
printed, so the replay could never reproduce this rule; every fidelity
comparison of a crypto strategy was unfaithful by construction for as long as it
stood. When a pair has been quiet for over an hour the entry now says so, so a
non-fill still has its explanation sitting next to it in the journal.

## The "no recent trades" guard was blocking real crypto trades (2026-08-03)

Yesterday's guard skipped a crypto pair whose last trade was more than fifteen
minutes old, on the reasoning that a pair with no prints has nothing to fill an
order against. The threshold came from a single incident — RENDER/USD frozen for
over an hour — measured on a Sunday night, and it shipped with that stated as a
guess.

It was a bad guess. Measured on a Monday midday, five of eight major pairs
exceeded it: DOT 31 minutes, ADA 21, LINK 32, AVAX 32, DOGE 166. Alpaca's own
crypto venue prints sparsely even on the most liquid names it lists, so the
guard was turning away perfectly tradable coins.

It is now two hours, and its job has changed: a backstop against the egregious
rather than a prediction. The real protection against a pair that cannot fill is
the non-fill cooldown, which acts on three actual failures rather than on a guess
about what a quiet tape implies — and now that crypto buys are immediate-or-
cancel, an attempt that fails costs nothing but the attempt.

## Two artefacts that were reading as findings (2026-08-03)

**"The replay invented BTC/USD"** — it didn't. The movers cache only gains a row
for a day once that day's *completed* daily bar exists, and today never has one.
A day with no row was treated as having no universe restriction at all, so on
today the replay was free to buy anything it had bars for, and the report
announced those purchases as inventions.

The same gap silently disabled the seeding added yesterday: seeds could join a
day that already had a row, but not open one — so on the only day that had any
trades, nothing was seeded. That is why two names you really bought still read
as "wasn't in the universe".

Both halves are now closed: a day the cache says nothing about is opened by the
seeds themselves. The trade-off is real and worth knowing — on such a day the
replay can no longer surface a name your engine missed, and the report says
plainly that the universe was handed over rather than rebuilt.

**"You sold ETH/USD on None ()"** — a sale that never happened, with no date,
about a position you are still holding. When the replay exits and the live trade
is still open, that is now its own verdict: *"The replay sold ETH/USD … You are
still holding it."* The row is stamped with the replay's exit, which is the only
moment it is about — previously it had no time at all and sorted to the top of
the log.

## Crypto fees are paid in the coin, and QT now knows it (2026-08-03)

A stream of Slack alerts said things like *"QT's open trades total 2.1322
AAVE/USD but the broker holds 2.12687 — not auto-corrected."* Nothing was wrong
with either number.

Alpaca charges crypto commission **in the coin it delivers**, so the position
that lands is smaller than the order's own reported fill by the fee rate. QT
recorded the fill, the broker held the fill minus the fee, and the reconciler —
which tolerates a mismatch of one part in a million — flagged every crypto entry
as unexplained drift. The gap in that alert is 0.249977%, which is Alpaca's
crypto fee to five decimal places.

Unlike genuine drift this is attributable: every fill paid it, in proportion to
its own size. So the journal is now scaled to match the broker and the
correction is written to the audit log, with no alert — a warning that fires on
every crypto entry teaches you to ignore the channel that also carries the real
ones.

Three guards keep it from swallowing anything else. It only applies to crypto
(US equities are commission-free and pay nothing in kind). It only applies to a
shortfall, never a surplus — a fee cannot give coins back. And it only applies
inside a band a little above Alpaca's top fee tier; anything larger is still
reported as before, untouched and unabsorbed.

## The daily replay was blind on the first day of every window (2026-08-03)

The same fault as the intraday one fixed earlier, in the other branch. A
day-gain needs a prior bar to measure against — the previous session for stocks,
24 hours back for crypto — and the daily scanner replay trimmed its bars to the
window's own first day, so that day had nothing to measure against and was
skipped without a word. A one-day window saw nothing at all.

It now loads a few days of reference bars ahead of the window. Those bars can
never trade, coverage figures still count only what is inside the window, and no
extra data is fetched — the bars were already loaded for the indicator warm-up
and were simply being thrown away.

## The fidelity replay can finally see the window it is judging (2026-08-03)

Two faults, both of which made a crypto comparison of the last few hours judge
nothing at all — and then blame your rules for the silence.

**The replay was looking at a different set of coins.** It rebuilds each day's
universe from the cached daily risers, ranked by the whole day's move. The live
scanner ranks a rolling 24-hour figure recomputed every minute. Those are simply
not the same list, so a coin you demonstrably bought could be absent from the
replay's — and every one of those trades was scored as a miss. The comparison
now hands the replay the names your own journal says the engine acted on, on the
days it acted, and says so plainly rather than passing it off as a
reconstruction: the report states that the universe was seeded, and that the
cached risers were re-filtered with today's scanner settings rather than the
ones in force at the time. A trade the replay could see and still didn't take
now reads as what it is — a signal difference, not a coverage gap.

**And the bars could never have arrived.** A crypto day-gain is measured against
the price 24 hours earlier, and the replay loaded bars only from the window's
own first day, so there was nothing to measure against and every bar was skipped
in silence. Worse, the missing bars were unreachable: the bar sweep only fetches
days that already have a completed daily bar, and today never does — so a window
running into today was permanently invisible, and the advice to "run a sweep"
could not have helped. The replay now loads a few days of reference bars ahead
of the window (they cannot trade, they only give the first bar something to
measure against) and downloads the window's own missing 15-minute bars itself.

## Three defects an audit found in yesterday's own work (2026-08-03)

An adversarial re-audit of the previous day's changes — including re-breaking
the code to check the new tests could actually fail — turned up nine places
where something could be broken with the whole suite staying green. Three were
real defects rather than missing tests.

**Crypto watchlist strategies were measuring the wrong day.** A crypto "day
gain" is the rolling last-24-hours change everywhere in QT — the scanner, the
watchlist page, the backtest, the optimizer. One path was still using the
midnight-UTC calendar day: the branch that every "watchlist" strategy and every
"scanner + watchlist" strategy goes through. Those strategies were deciding
entries on a number nothing else in the app agreed with — just after midnight
UTC everything read about 0% and nothing could qualify, and by late evening the
same coin read at its daily peak. The fidelity report was blaming the resulting
disagreements on the strategy.

**The non-fill cooldown was releasing itself after about fifty minutes.** When
the cooldown blocks a symbol it writes a note in the journal each cycle — and
those notes were pushing the original failures out of the window it reads to
decide the cooldown is still warranted. So the evidence expired, the symbol was
retried, and the twelve-hour ceiling could never be reached. A pair evaluated
every minute round the clock defeated it fastest, which is precisely the case it
was built for.

**The engine watchdog was blind while the US stock market was shut.** It only
alerted when the market was open, so a crypto book — which trades continuously —
had no stall detection for roughly three quarters of the time it was actually
trading. The engine could die on a Friday evening and nobody would be told until
Monday. It now alerts whenever an enabled crypto strategy exists, and stays
quiet out of hours for a stocks-only account.

## Explanatory text stops sitting in a narrow column inside a wide card (2026-08-02)

The width rule for prose was measured in `ch` — the width of a "0" — which
scales with font size, so two paragraphs in the same card ended at two
different places: 550px for a grey hint, 666px for the verdict line beside it.
It also only applied to paragraphs sitting *directly* inside a card, so
anything nested one level deeper ran the full window width next to a capped
neighbour. Three different right edges in one card.

Prose now uses one fixed measure everywhere inside a card, so every paragraph,
list and verdict lines up on the same edge. Tables, charts and stat rows are
untouched and still use the full width — that is what the wide layout is for.

The longer teaching passages on the Optimizer — how the search works, how to
read the plateau bars, what the basket ranking does and doesn't tell you — moved
behind one-line "how this works" toggles, so the page leads with your results
instead of three paragraphs of explanation. Warnings, and anything describing
what a particular run actually did, stay visible and cannot be collapsed: a
caveat you have to click to discover is not a caveat.

## Clone a strategy, and see where each one came from (2026-08-02)

**Clone.** Every strategy row has a Clone button. It makes an exact copy under
the name "… (copy)", so trying a variant no longer means retyping a dozen
settings and hoping the one that matters carried over. The copy always arrives
switched off, and it is listed underneath the strategy it came from rather than
as another lookalike in the list.

**Crypto no longer starts confined to US stock hours.** A hand-built crypto
strategy used to quietly inherit a 09:30–15:30 trading window, shutting it out
of roughly three quarters of a market that never closes. Crypto now starts with
no window, and switching a strategy to crypto clears the one it had. The setting
is still there if you deliberately want crypto traded only during US hours — it
now tells you how much of the day that costs.

**The list explains its own grouping.** Strategies group under the one they were
searched or copied from, but anything currently enabled keeps its own top-level
row, so real money is never hidden behind a fold. That made one relationship
look like two different things. Rows that came from another strategy now say
"from &lt;name&gt;" beside their generation badge, so the link is visible even when
there is no nesting to show it. The count above the list also stopped counting
groups you cannot see — it now reports only what is actually folded.

## The scanner stopped offering you dollars (2026-08-02)

USDC/USD was showing up as a passing crypto candidate with a "+0.03% gain". USDC
is a stablecoin, engineered to be worth exactly one dollar, so that 0.03% is
measurement noise rather than a move anyone can profit from — and a strategy
with a loose enough gain threshold would have bought a dollar for a dollar,
spending real budget and one of its limited position slots on something that
cannot go up.

QT now knows the fixed list of dollar-pegged coins and skips them before they
reach a strategy, so they no longer have to be added to the exclude list by
hand. When one is skipped the scanner says so on its own line — "pegged to $1 (a
stablecoin can't trend)" — rather than letting a name quietly vanish.

Gold-backed coins like PAXG are not affected: they track the gold price, they
genuinely move, and they remain fair game. (Paxos Gold and Pax Dollar differ by
one letter, which is exactly the sort of thing that gets fixed wrong.)

## Crypto buy orders no longer linger at the exchange (2026-08-02)

When QT placed a market order for a coin, that order stayed alive at the broker
after QT had waited six seconds, given up and moved on. That is how a RENDER
order sat there doing nothing while the next cycle placed another one, and the
one after that.

Crypto buys are now **immediate-or-cancel**: the exchange fills whatever it can
at once and throws the rest away itself, so an order QT has stopped watching
cannot come back to life. If only part of it fills, QT records what it actually
bought rather than what it asked for, so the position on the books matches the
one at the broker. If nothing fills, the trade is logged as rejected with the
broker's own reason.

Share trading is unchanged, and so is every sell order — deliberately. A buy
that half-fills is fine; a *sell* that half-fills would leave a position part
sold while the journal still claimed all of it, and the next cycle would try to
sell shares that were already gone.

## Fidelity, part three: "the replay was watching and passed" was a guess (2026-08-02)

The sentence that started all of this — *"The replay was watching this symbol
and passed… This is the kind that points at a real bug"* — was being printed
without anything to back it up.

The report tracks whether each missed trade was inside the universe the replay
covered, and that has three possible answers: inside, outside, and **unknown**.
Only two were ever written down. "Unknown" fell through to the wording for
"inside", so a report that had no idea whether the replay was even looking at
XRP said it was watching and passed.

It was always unknown for a scanner strategy, because the scanner replay
deliberately returned an empty symbol list — reasonable on its own terms (a long
stock sweep touches thousands of names) but read by the comparison as "covered
nothing". The replay now reports the names it actually used whenever the set is
a sensible size, so the distinction can be made at all; when it genuinely can't
be, the report says so instead of guessing.

Also fixed: on a split comparison the "why no trades" note was taken from the
first stretch rather than the one with the trades. It was quoting a VWAP
rejection from a stretch that had no live trades at all, under a rule that had
since been switched off — a true sentence about the wrong period, which is worse
than silence, because it names a setting you then go and change.

## Fidelity, part two: the scanner replay had its own way of choosing bars (2026-08-02)

The previous fix taught the fidelity comparison to pick intraday bars for a
short window — and the report kept saying "the replay passed on XRP/USD"
anyway. A strategy whose universe includes the scanner takes a different route:
its bars come from the cache, and that route decides daily-or-intraday from how
much of the mover list the intraday cache covers, ignoring the requested bar
size completely. One uncovered symbol sent the whole thing back to daily bars.

Which cannot work at all on a short window, and not merely poorly. A daily bar
is stamped at the START of its day, so a window running 23:18 to 03:09 contains
no daily bar even though the day itself has one. The replay had nothing to
examine, took no trades, and every real buy was scored as one it missed.

For a window under two days the cache now uses whatever intraday bars it has and
names the symbols it had to leave out — the same way it reports any other gap.
Longer windows keep demanding full coverage, because there the fallback is a
worse answer rather than no answer. And if a short window has no intraday bars
at all, it now says so and points at the sweep instead of returning an empty
replay dressed up as a verdict.

## The fidelity report was blaming your strategy for its own blind spot (2026-08-02)

A 3.5-hour crypto stretch came back reading "you bought ADA/USD, the replay did
not — this is the kind that points at a real bug", six times over. It was a real
bug, but in the comparison, not in the strategy: the replay had not examined a
single bar. Three faults stacked up.

**It replayed a 3.5-hour window on daily bars.** The bar size was chosen purely
from which rules a strategy uses, never from how long the window is — and a
window shorter than a day holds one daily bar or none. Window length is now part
of that decision. Strategies whose signals are daily (MACD, RSI) are left on
daily bars deliberately: computing those off 15-minute closes would be a worse
distortion than the one being fixed.

**Nothing was fetched from before the window.** A day-gain needs something to
measure against — the previous session's close for a stock, the price 24 hours
back for crypto. History before the window was only fetched when a strategy used
MACD, RSI or ATR, so for everyone else the opening stretch had no baseline, and
bars without one are skipped in silence. Every replay now reaches back far
enough for its first bar to mean something.

**The warm-up is now read from each strategy's own settings** rather than one
number for everybody, and it is the same lookback the live engine uses — which
is the entire point of a fidelity check. A 12/26/9 MACD gets the engine's
120-day window; a 90-period ATR gets more, because a flat constant would leave
its stop undefined for the start of the window and quietly drop those entries.

**And when a replay evaluates nothing, it now says so** instead of reporting
"no bars satisfied all entry conditions" — a sentence that sends you tuning
rules which were never consulted.

## Crypto pairs that aren't actually trading are skipped (2026-08-02)

The clue that explained RENDER/USD was hiding in plain sight: its last trade
price sat at exactly $1.3749 for over ninety minutes while the 24-hour change
derived from its bars kept moving. Every entry rule reads the change, so every
rule waved it through — and every order then sat unfilled, because a pair with
no prints has nothing to fill against.

A crypto candidate whose last trade is more than 15 minutes old is now skipped
before any price rule looks at it, and the trace says why: *"no trades on this
pair for 90m (max 15m) — nothing to fill against"*.

This is what the $-volume floor was reaching for and couldn't quite grasp.
Volume only correlates with tradability, and the numbers swing with the day of
the week, so a floor set on a quiet Sunday is too loose by Wednesday. The age of
the last print measures the thing itself.

Stocks are exempt: a share's last trade is legitimately hours old whenever the
market is shut. And a *missing* timestamp counts as unknown rather than stale —
if Alpaca ever changed that field, failing the other way would stop every crypto
entry at once.

## A symbol that won't fill now stops being retried every minute (2026-08-02)

RENDER/USD submitted and cancelled an order every sixty seconds for over an
hour — forty orders, forty identical journal rows, and not one of them could
ever have worked. Alpaca accepted each one and nothing on that pair traded, so
there was nothing to fill against.

Three consecutive non-fills on a symbol now buy it an hour off, and each further
miss doubles that up to half a day. A genuine blip — a fast tape, a momentary
gap — costs the symbol one hour; a pair that structurally cannot fill puts
itself away without help. The wait is measured from the last miss, so the moment
it lapses exactly one attempt goes through: if it fills the streak is over, and
if it misses the window doubles. The trace names it, like every other rail:
*"cooling off after 3 non-fills (0.4h of 1h)"*.

A fill clears the streak. Rail rejections neither count toward it nor clear it,
because never having placed an order is not the same as having placed one that
missed. The count is read back off the journal instead of being held in memory,
so restarting the container doesn't hand a dead symbol a clean slate.

## An order that didn't fill now says what the broker said (2026-08-02)

"The order did not fill" was covering four different problems at once: the order
was still working when we gave up, the broker expired it, the broker rejected it
after having accepted it, or it genuinely sat with nothing to trade against. The
journal row read the same in all four cases, so it could tell you *that* nothing
happened but never *why* — RENDER/USD retried every sixty seconds for forty-one
minutes and each of the forty rows said exactly the same thing.

Rejected entries now carry the broker's own status, how long we waited, and how
much of the order actually filled: *"market order did not fill in 6s (broker
status: pending_new, filled 0 of 72.732562)"*. Unfilled exits carry the same
detail in the audit log.

The subtlety worth knowing about: QT cancels an order it has given up on, and
that cancel changes the status to "canceled" a moment later. Reporting the
status *after* the cancel would just be reporting our own action back at us, so
the status is now captured at the moment we stop waiting, before the cancel.

## Times are shown in a timezone you choose — ET by default (2026-08-02)

Timestamps were being displayed wrong, and the cause was not the formatting: the
API emits UTC, but most endpoints stamped it *without an offset*. A browser reads
an offset-less timestamp as **local** time, so UTC wall-clock values were shown
wearing a local label — every one of them off by your distance from Greenwich.

**Settings → Display** now sets the zone every time in the app is rendered in,
defaulting to **America/New_York** because that is the market's zone. Storage is
untouched: the database and the API stay UTC, and this is purely how it is drawn.
Columns whose whole point is *when* something happened now name the zone in their
header, so a time in a comparison table can't be misread.

It also fixed a bug nobody had reported: the run-status elapsed clock parsed one
of those unstamped timestamps, so east of Greenwich the start time landed in the
future and the clock sat at "0s" for entire runs.

Calendar days — a trading day like `2026-08-03` — are deliberately NOT converted.
They are already resolved to the market's day, and pushing them through a zone
would shift them by one.

## The Strategies page is a list you can read again (2026-08-02)

Twenty-three strategies in a card grid meant five columns of ~270px, and at that
width nothing fitted: the summary line wrapped, and the "why it did / didn't buy"
trace — which is prose — wrapped to one word per column. The cause was that a
folded row and an expanded one want opposite widths, and one grid has to serve
both.

**One full-width row per strategy** now, with the fields in fixed columns, so the
whole list reads as a table you scan down with every sleeve and open-count
aligned. Expanding gives the row the entire page, which is what the trace and the
holdings table needed all along.

**Search drafts are folded under the strategy they came from.** A lot of the
crowding was not strategies at all but optimizer lineage — six entries for one
scalper, each a search off the last. The parent-child link was already recorded;
it just wasn't shown. A family is now one row plus a quiet "▸ 4 more from
parameter searches on this". The one rule that overrides it: **an enabled
strategy is always a top-level row**, never tucked behind a disclosure, because
something that is trading must not be a click away.

**The page is live now, and says how live.** Nothing on it used to refresh: the
open-position counts and both expandable panels were read once and then aged
silently, and the two panels didn't even age the same way — one re-read on every
expand, the other cached its first answer forever, with nothing on screen to tell
them apart. The list and any open panel now re-read every 30 seconds (never on a
hidden tab), and each panel carries an **"as of 14:32:07"** stamp. Staleness you
can see beats staleness you have to guess at, which matters most when you are
watching a strategy trade.

That meant the Enabled / Disabled split had to go — a family is usually one
enabled parent and a pile of disabled drafts, and the split tore it in half.
State is a filter now, with enabled-first as the default order, alongside search
(names **and** symbols — "what's trading NVDA?" is a question you ask the list),
an asset-class filter, and sorting. Grouping can be switched off, because it is a
claim about how rows relate and you should be able to see the raw list when you
doubt it.

## Fixed: a strategy edited before its first trade crashed the fidelity report (2026-08-02)

The exact shape of a new strategy's first hour — create it, tweak it once or
twice, watch it trade that afternoon — produced a **500**.

The window is cut at every configuration change, so those morning edits ended a
stretch before the engine had ever traded. The replay is separately held back to
the bar containing the first real trade, and that hold-back was pinned to the
FIRST stretch on the assumption that only the first could straddle go-live. With
an edit in between it doesn't: go-live lands in a later stretch, and stretch one
was asked to replay a window ending hours before it began. The backtest refuses
that outright, as a validation error, which reached the user as an unexplained
server error.

Stretches that end before the hold-back are now dropped rather than replayed —
they cannot contain a trade, so replaying them could only invent trades in a
period the engine wasn't running, which is the very thing the hold-back exists to
prevent. And a stretch whose replay would start after it ended is now recorded as
a skipped stretch instead of escaping as a 500.

## "Nothing happened" is now an answer, not an error (2026-08-02)

Enable a strategy, open the fidelity report, and it refused: *no trades, nothing
to compare*. That was the wrong response to the commonest first question a user
asks — **is this thing working?** — and it hid the more interesting half of the
answer.

The report now runs anyway. Whether the **replay** would have traded in that
stretch is exactly the question, so a backtest that bought three things the live
engine never touched is a real finding that a refusal was burying. And when
neither side traded, it says so in words: *nothing traded on either side — that
is an agreement, not a failure.*

It also says **when the strategy went live**, to the minute, as the first row of
the timeline, and starts the window there. Nothing recorded that moment before —
enabling flipped a boolean, and a boolean has no timestamp — so strategies now
record it (migration 0014). Ones already running when this shipped have no such
record; for those the moment is recovered from the audit log — including after a
rename, since every name a strategy has ever carried is already in its config
snapshots. Only when no audit line survives at all does the report say the moment
is unknown, rather than inventing one.

## The scanner-replay cache now builds and prunes itself (2026-08-02)

Backtesting a scanner strategy used to require finding a button in Settings and
pressing it once. Nothing told you that, and until you did, the backtest simply
refused. That was never a decision worth asking a user to make — the app already
knows whether it needs the data.

**Corrected the same day:** the build asked "are there daily bars?" when what a
scanner replay needs is the day-by-day *movers*. An ordinary backtest caches the
bars of whatever symbols it tested, so on any instance that had ever run one, the
cache looked built and the automatic build never ran — leaving the very error it
was meant to remove. It now asks about movers.

**It builds itself.** When an enabled strategy uses the scanner as its universe
(alone, or alongside your watchlist) and there is no cache for that asset class,
QT downloads a year of history and keeps it current from then on. It also runs
shortly after startup, so a strategy you create today doesn't wait for tonight.
The gate moved from "has a cache already" to "does any strategy need one", which
keeps the property that mattered: an asset class no enabled strategy replays
still costs nothing, ever.

The **Re-rank** button is no longer part of any normal path either. Every full
sweep ends by ranking, and the nightly run re-ranks the recent days — it is now
only there for after a change of criteria.

**And it prunes itself,** because the 15-minute bars are the one table that grows
without bound: a daily bar is one row per symbol per day, a 15-minute bar is ~26
a day for a stock and ~96 for a crypto pair, for every mover any backtest ever
touched. Bars older than **730 days — the longest window a backtest can even
request** — are reclaimed nightly. Pinning retention to that limit rather than a
tighter number means a prune can never cause a re-download: it only removes bars
nothing is able to ask for. `QT_BAR_CACHE_KEEP_DAYS` lowers it if disk is tight,
or `0` keeps everything forever. Daily bars are never pruned — they're cheap, and
every past day's movers list is reconstructed from them.

## "Scanner + watchlist" strategies are now backtested as both (2026-08-02)

A strategy whose universe is **scanner *and* watchlist** was being replayed
against the watchlist alone. The scanner half — the day's risers, which is
usually where such a strategy does most of its trading — never entered the
replay at all. Nothing said so: the result came back looking complete, just
describing half the strategy.

That affected every path that replays history — the backtest, the optimizer's
search, and the fidelity comparison — so all three were wrong the same way. In
the fidelity report it was worse than a wrong number: every scanner-driven buy
came back as "the replay wasn't even looking for it", which reads exactly like a
bug in the backtester rather than a hole in the universe it was handed.

Now "both" replays each past day's cached risers, with the watchlist names
**eligible throughout** — they can be bought on any day, not only the days they
happened to rise. Passing an explicit symbol list still means "test exactly
these", so a deliberate two-symbol experiment is untouched.

## Fidelity: a window you edited is now compared piece by piece (2026-08-02)

The last two entries were the machinery. This is the thing they were for.

Until now, editing a strategy partway through a period you were comparing left
the report with only one honest move: tell you the comparison was compromised and
stop. The replay used today's settings for the whole window, so every trade made
before your edit was being judged against a strategy that didn't exist yet.

The window is now **cut at the moments the configuration changed** — every save
of the strategy, and every edit of the basket it points at — and each stretch is
replayed with the settings that were actually live during it. The header says how
many stretches, and the drift list below it changes meaning accordingly: it now
shows you *what moved*, rather than warning you that the answer is wrong.

**What splitting cannot do, said plainly on the page rather than buried here.**
Each stretch's replay starts with a fresh account and no open positions. Real
trading did not restart at those moments — cash and holdings carried across them.
A stretch that begins with the full budget has room the live account did not, so
across a cut the replay leans towards taking more trades than reality did.

And a **trade opened in one stretch and closed in another** is beyond all of them:
the first stops watching at the cut, the second starts holding nothing. Those are
counted and named. Their entries still count — the entry was a real decision — and
their exits are left out of every exit number, exactly as a trade you closed by
hand is. They are counted *separately* from hand-closed exits, because "you sold
this yourself" and "no stretch could see this trade end" are different claims and
call for different responses.

Three things it deliberately declines to do. A **rename** doesn't split anything:
every save writes a version, and cutting the window for a change that cannot move
a single trade would pay a boundary's cost for nothing. **Past eight stretches it
stops and says so** — at that point the resets describe the split more than the
backtester, and narrowing the window is the better answer. And **imported trades
are never split**: they came from another machine, whose edits this one has no
record of, so cutting on local history would be cutting on unrelated events.

## A backtest can be pointed at a config, not just at a strategy (2026-08-02)

Every trade already records the exact settings that produced it. Nothing could
use that, because the replay always looked the strategy up and got **today's**
settings — so tightening a stop after a trade quietly changed the question from
"does the backtester reproduce reality?" to "does today's strategy reproduce
yesterday's trades?".

The replay now takes a **config and a symbol list** rather than a strategy id, so
a saved snapshot can be handed to it directly. The universe counts as part of the
config: replaying today's basket against trades made from an older membership is
the same mistake as replaying today's stop.

The Backtest page is unchanged and still replays your strategy as it stands —
that path is now a two-line wrapper over the same code, so there is still one
implementation of a backtest and nothing for the two to drift apart about.

## A backtest can now be told when to stop, not just when to start (2026-08-02)

Every replay QT has ever run was "the last N days, up to right now". Useful for
"how would this do?", and no use at all for "what happened between the 12th and
the 3rd" — which is exactly what the fidelity check needs to ask once a strategy
was edited partway through the period being compared.

A backtest now takes an explicit **start and end**. Ask for `days` and nothing
changes; give it a window and it replays that window and nothing else.

**The end of a window is stricter than its start, deliberately.** Bars before the
start are warm-up: they feed MACD, RSI and ATR so those signals aren't dead for
the first weeks, and they trade nothing. Bars after the end are not the mirror of
that — they are dropped completely, and they are not even allowed to re-price a
position you were still holding when the window shut. Letting them would value
that holding at a price the period could not have known, and the equity curve,
the unrealized P&L and the drawdown would then all quietly describe a longer
stretch than the header claimed. A position open at the end is marked at the last
price *inside* the window. The window's end is the end.

Scanner replay follows the same line: the cached movers and bars stop at the
window too, so a replayed day's candidates are that day's risers and not a later
day's. Nothing here is visible in the app yet — it is the machinery the next
change needs.

## You name the search draft yourself, before it's saved (2026-08-02)

Saving a draft off the optimizer used to fail for anyone with a descriptive
strategy name. The draft was named for you — your strategy's name plus
"(search draft)" — and strategy names are capped at 80 characters, so
"crypto - intraday scalper good tester v2 with ATR" plus the suffix simply
didn't fit. Worse, you only found out **after** the search had finished, when
you clicked Save and got a validation error about a name you never chose. The
search wasn't lost, but it certainly felt like it.

The Save block now has a **name field**, filled in with that same default —
except the default is now guaranteed to fit. When the strategy's own name is
too long it's shortened (at a word boundary, with an ellipsis) rather than the
"(search draft)" part being dropped, because that suffix is how you spot
search-born drafts in your strategy list.

The field is capped at 80 characters as you type and shows how many you've
used, and Save stays disabled until there's an actual name in there. So the
name is settled before anything is sent, instead of being rejected afterwards.

Everything else about the flow is unchanged: the draft is still created
**disabled**, still mirrors the tested strategy's universe and sizing, and
still records which strategy it came from and over how many days.

## Real broker fees are now recorded — per day, not per trade (2026-08-01)

The previous entry ended on "still not recorded: fees on actual paper/live
trades". They are now. Every morning at 05:00 ET, QT pulls Alpaca's fee
activities (`CFEE`, `FEE`) and stores each one exactly as the broker reported
it. Nothing to configure.

**They are shown at account level, not per trade, and that is deliberate.** An
Alpaca fee activity looks like this — and note what *isn't* in it:

    { "id": "...", "activity_type": "CFEE", "date": "2022-08-12",
      "net_amount": "0", "symbol": "ETHUSD", "qty": "-0.000195",
      "price": "1884.5", "status": "executed" }

No order id. No side. No time — only a *date*. So on any day the bot traded ETH
more than once, nothing in what Alpaca sends says which of those trades a given
fee belongs to. We could have split fees across trades by symbol and day and
printed a confident per-trade number, and it would have been a guess wearing a
dollar sign. The journal's **Fees** column therefore shows "—" for every trade,
and the real total sits under the table where it can be stated as a fact.

Two smaller honesty details. Alpaca charges the crypto fee **in the coin you
receive**, not in dollars — buy ETH and the fee is paid in ETH. Converting that
to dollars means using the broker's mark, so any total containing one is
labelled *(estimated)*. And if Alpaca sends a fee we can't value at all, the UI
says how many, so the total isn't read as complete.

The P&L column in the journal is still gross, and now says so.

**Only live accounts will produce numbers here.** Paper accounts simulate fills
but don't post real fee activities, so on paper this job runs, finds nothing,
and correctly reports "no fees" rather than inventing them.

## One timeline: every buy, sell and edit, by the clock (2026-08-02)

The trade log grouped by day and kept the strategy edits in a separate list, so
reading it meant merging two things in your head — and the merge was the point.
"The replay invented four trades" means something entirely different once you can
see the universe widened eleven minutes earlier.

Now it is a single stream, ordered by the exact moment each thing happened:

> *2026-07-29 **14:33** · TMLN · bought · match — Both bought TMLN.*
> *2026-07-29 **16:02** · — · edited · strategy changed — Universe "basket" →
> "scanner". 3 real trades followed before the next change.*
> *2026-07-30 **09:15** · TMLN · sold · timing differs — You sold on 2026-07-30
> (trailing stop); the replay held until 2026-08-01 (stop-loss).*

Buys and sells are separate events at their own timestamps, because a position
bought Monday and sold Thursday is two things that happened, and a row dated
Monday hides when the sell landed. Times are exact and unrounded: "the replay
sold three hours later" and "sold a day later" are different findings, and a
day-grouped log cannot tell them apart.

Sales of trades the replay never took are listed too, marked as having nothing to
compare against. A timeline that quietly drops them isn't a record of what
happened.

## The replay no longer gets a head start on go-live day (2026-08-02)

If a strategy went live at 14:30, a replay that opened at midnight had the whole
morning to itself. When a symbol looked better at 10:00 than it did at 14:30, the
backtest bought the 10:00 setup — which the engine, not yet running, never saw —
and the report called it a trade the backtest invented. The same false verdict
the window was meant to prevent, compressed into day one.

It could not simply start at 14:30 either, for two reasons pulling opposite ways.
Trades are matched by DAY, so a window opening at 14:30 puts that day's real
trades outside itself and loses them. And the bar that *caused* the first trade
opened before the fill, so gating at 14:33:12 skips it and the replay misses the
very trade it is being judged against.

They are two different bounds and are now treated as such: the compared stretch
opens at midnight so the day's trades count, while the replay may only trade from
**the bar the engine first acted in**. That admits the triggering bar and nothing
earlier. On a daily replay it makes no difference — one decision point covers the
whole day, so there is no morning to steal.

## The fidelity window is worked out, not asked for (2026-08-02)

The "History (days)" box is gone. Once the window was being clamped to the
strategy's own lifetime anyway, the field implied a choice that no longer
existed — and the number it invited was wrong in the only direction that
matters: too long.

The comparison now runs over **the strategy's whole trading life** in the mode
you picked, worked out from the journal. It shows the period it used and when
that strategy first did anything, so nothing is hidden behind the automation.

There are still two ways to narrow it, both of which come to you rather than
being typed: the suggested stretch between edits, and the button that returns you
to the whole period.

## Fidelity now reads as a comparison, and stops replaying history that never happened (2026-08-02)

Two problems, and the second was making the first look worse than it was.

**The window no longer starts before the strategy did.** Asking for 90 days of a
strategy that has been running for five replays 85 days in which it did not
exist — and every trade the backtest takes in that stretch is counted as one it
"invented". There can be dozens, none of them say anything about the backtester,
and they bury the handful of days that do. The comparison now begins at the
strategy's first recorded activity in that mode, and says so. Ask for a window
that ends before the strategy existed and it refuses outright rather than
comparing an empty period against a replay with 90 days to fill.

**And the result is now a trade-by-trade account, in order, in words:**

> *2026-07-29 · XYZ · **match** — Both bought XYZ (live 14:14, replay 14:00) and
> both sold on 2026-07-30 — take-profit: +10%.*
>
> *2026-07-29 · ABC · **exit timing differs** — Both bought ABC (live 15:35,
> replay 15:30). You sold on 2026-07-31 (trailing stop: -4%); the replay held
> until 2026-08-01 (stop-loss: -10%).*
>
> *2026-07-30 · QQQ · **replay missed it** — You bought QQQ at 10:02. The replay
> did not. It wasn't in the universe the replay covered, so it was never looking
> for it.*

That second line is a bug report. "1.5% agreement" is not. The totals are still
there above it, but the log is the part to read — it distinguishes an exit fired
a day late from a symbol the replay was never watching, and those are completely
different problems.

## Backtest fidelity moved to the Backtest page (2026-08-02)

It was in Settings, which was the wrong place: it exists to say whether your
backtests can be believed, and that is not a setting.

It now sits at the foot of the Backtest page, collapsed. Last on the page on
purpose — "can I trust this?" only means anything once there is a result to ask
it of, and the measured trading cost it produces is meant to go straight into the
spread setting on the form above it.

## Fidelity: show the edits next to the trades, and offer a window worth using (2026-08-02)

Running the comparison over 90 days of a strategy edited 21 times produced 1.5%
agreement — and that number said nothing about the backtester. Every comparison
across a churned window mostly measures the churn.

**The edits now appear alongside the trades.** A collapsible list gives each
change: when it happened, what moved, and how many real trades were made under
the stretch that followed. "48 trades the backtest invented" is unreadable as a
flat list; "the universe widened on the 24th, and 30 of them come after that" is
a finding.

**And it offers you a window worth comparing.** It finds the longest stretch you
didn't edit, says how many trades are in it, and gives you a button to compare
exactly that. Ranked by trades rather than by length on purpose — a long quiet
stretch proves less than a short busy one, because the sample size is what the
verdict rests on. A stretch with a single trade isn't offered at all: that's a
smaller anecdote, not a better comparison.

This is what the windowed replay was for. A comparison can now name a period that
**ended in the past**, which "the last N days" cannot express, and the trade list
is bounded at both ends — without that, every trade after the chosen stretch
would be counted as one the backtest missed, turning the fix into a worse report
than the problem.

## Basket changes are tracked to the moment, not the day (2026-08-02)

Basket membership is recorded with a full timestamp. An edit at 14:32 is stored
at 14:32 — a trade at 14:00 resolves to the old list, one at 15:00 to the new.
Nothing is rounded to end-of-day or start-of-next.

Using it well took two corrections.

**The comparison now anchors on the first trade, not the last.** Say the basket
holds NVDA, a trade happens, MSFT is added, another trade happens. Measured
against the most recent trade, membership then is identical to today's — so the
report would say nothing changed, while the earlier trade ran on a universe
without MSFT in it. Measured from the first, the difference is visible.

**And it counts the edits made during the window.** A basket that changed and
then changed back looks identical from any two points in time, so no
before-and-after comparison can see it — but the trades in the middle ran on a
list neither endpoint shows. The count is the only thing that can say so, and it
is reported separately because "the basket was edited 3 times while these trades
were being made" is a different claim from "these two lists differ".

## Baskets are versioned now too (2026-08-02)

A strategy's config version records **which** basket it uses — never **who** is
in it. So adding or removing a symbol changes what that strategy trades while its
own config version stays byte-identical.

That gap was worse than having no record at all. The fidelity check compares the
config that produced a trade against the one being replayed; reading today's
membership it would find nothing different and report "no configuration drift" —
a confident statement of something false, on exactly the comparison you were
using to decide whether to trust the backtester.

Every basket edit now snapshots its membership, so "who was in Banking when that
trade was made?" has an answer. The fidelity report uses it, and names what
moved: *Basket members: 12 symbols (since removed: WFC) → 13 symbols (since
added: MS, AIG)*.

Two things it deliberately won't do. A basket with no snapshots yet — one that
predates this, or that nobody has edited since — reports **unknown** rather than
assuming today's members, because a guess there is indistinguishable from "no
change", which is the one wrong answer that matters. And deleting a basket takes
its history with it: deletion is already blocked while any strategy points at it,
so once it's gone there's nothing left for the history to explain.

## Fidelity: say when the strategy was edited after it traded (2026-08-02)

Every trade already records the config version that produced it. The fidelity
report now uses that, because without it the comparison can be quietly answering
the wrong question.

The replay runs the strategy as it stands **today**. Change its universe, its
sleeve budget, how many positions it may hold, or any entry or exit rule, and
you are no longer asking "does the backtester reproduce what happened" — you are
asking "does today's strategy reproduce yesterday's trades". Those look identical
on screen and mean completely different things.

The report now names exactly what changed: *Universe scanner → basket; Sleeve
budget 500 → 2000; Exit stop_loss_pct 4 → 6*. A universe change is the obvious
one, but a wider sleeve or a higher position limit matters just as much — they
don't change which symbols qualify, they change how many trades fit and how large
each one is, so the replay takes a different set.

If the trades span **more than one** config version, it says so plainly: the
strategy was edited mid-window, and no single replay can be faithful to all of
those trades — not even one using an older config.

## Fidelity: say WHY nothing matched, instead of blaming the backtester (2026-08-02)

The first real run reported 0% agreement and twenty rows all saying the same
thing: "traded for real, not replayed — usually missing bars." That guess was
wrong, and the report had the information to know better.

The giveaway was in the buckets: **invented by the backtest = 0**. If the replay
had picked *different* trades that number would be non-zero. Zero meant it took
no trades at all — so it was never a matching problem.

Two causes, both now handled.

**It asked for the wrong bar size.** The comparison always requested daily bars.
A strategy whose rules need intraday ones then rejects every entry, trades
nothing, and gets reported as having "missed" all your real trades — when it was
simply handed a resolution it couldn't trade on. It now uses the bar size the
strategy actually demands, exactly as the backtest page does.

**It couldn't tell a mismatched comparison from a broken backtester.** If your
real trades are in symbols the replay was never pointed at — usually because the
strategy's universe was edited after those trades were made — then no replay
could ever find them. The report now checks each missing trade against the
universe it actually replayed and says so: "18 of the 20 traded symbols aren't in
the universe the replay was pointed at (MS, AIG, ALL…)". That is a fixable setup
problem, not a fault in the backtester, and the two need opposite responses.

When the replay takes no trades at all, the panel now leads with that fact plus
the backtester's own account of why — it counts every rejection reason as it goes
— rather than making you infer it from a screen of identical rows. And a row
whose symbol genuinely was in the universe no longer asserts "missing bars" as
though that were established.

## Fidelity: a trade you closed by hand isn't a backtest failure (2026-08-02)

Force-exiting a position from the dashboard is *your* decision, not a strategy
rule — the backtester has no way to know you pressed sell on a Tuesday. Left
alone, the fidelity report would have punished it for that twice.

The obvious harm: the exit would count as a disagreement, dragging down
"left for the same reason" and "left on the same day" as though the replay's exit
logic were broken, when the replay was never consulted.

The harm that actually mattered: the gap between your discretionary exit price
and the rule-based one was landing in the **measured trading cost** — the number
meant to be typed into the backtest's spread setting. That gap isn't slippage,
it's the distance between two different decisions, and letting it in would push
every future backtest wrong on the strength of a button press. One hand-closed
winner could have moved the suggested cost from a fraction of a percent to tens
of percent.

Now the **entry still counts** — it was a genuine strategy decision and its fill
is real slippage — while every exit-side number skips it: exit rule, exit day,
exit price and the P&L comparison. The report says how many trades this applied
to, so if most of your exits were by hand you can see that the exit half is
describing very little.

The same treatment covers the other endings no strategy chose: an account reset,
and reconciliation finding the broker no longer holding the position.

## Check the backtester against what really happened (2026-08-02)

Settings now has a **Backtest fidelity** panel: point the backtester at a stretch
you have already traded and see whether it agrees with reality.

It reports two things that mean different things, and mixing them up is how
people fool themselves.

**Did it pick the same trades?** Every decision either side made lands in one of
four buckets — matched, missed by the backtest, invented by the backtest, or
blocked by a safety rail. That last one matters: the engine *wanted* the trade
and a rail refused it, which is not a backtest error and is counted separately so
it can't be mistaken for one. Because the entry, exit and rail code is shared
between the live engine and the backtester — one implementation, not two — a
mismatch here always means the replay saw a different *market*, not that it
followed a different strategy.

**What did the fills really cost?** Given the same decision, how far the real
fill sat from the simulated one. This is the part that stays useful indefinitely:
it produces a measured spread cost to type into future backtests, so they stop
being optimistic by an amount nobody had measured. It depends on your broker,
your symbols and your order sizes, so it never becomes a solved number the way
the trade-picking half should.

Start on **paper**. Whether the replay picks the same trades is exactly as
testable there, and paper has the volume. What a fill costs is not — the broker
simulates those fills — so the panel says so plainly rather than presenting a
simulated number as a measurement.

Two guards worth knowing: with fewer than about 30 matched trades it says the
sample is too thin instead of printing a confident percentage, and if the replay
had days with no price data it says so first, because a "missed" trade on a day
with no bars is a gap in the cache rather than a fault in the replay.

There's also an export endpoint, so a production instance can hand its real
trades to a development one for the same comparison. Trades only — no keys, no
account numbers, no settings.

## Stocks get everything crypto got; the generation warning comes first (2026-08-02)

This week's replay work was all driven and checked against crypto. The stock side
uses separate tables, a different day stamp and a different sweep, so "it works
for crypto" proved nothing about it. Checking it turned up a bug that only
affects stocks.

**A stock daily bar is stamped 14:00Z — and so are plenty of real 15-minute
bars**, because that is the middle of the trading session. The code that decides
which held days still need proper intraday bars was telling a stand-in from a
real bar by its timestamp, so genuine 15-minute bars were being read as
stand-ins. The effect: days that were already fully covered looked uncovered and
were re-downloaded on **every single run**, forever. Stand-ins now carry an
explicit mark instead of being guessed at.

The rest of the stock path is verified rather than assumed: the daily fill, the
gap detection, and the top-up all use the stock tables and the stock sweep.

**The "Generation 3" warning now appears before you run**, not only on the
result. A search takes minutes, and being told afterwards that the number was
never independent is the wrong moment to learn it. Pick a strategy that came out
of an earlier search and the optimizer says so immediately, with what would
actually buy you fresh history (different symbols, or waiting — not a different
day count, since every window ends today).

## Portfolio backtests get mixed resolution; the optimizer stops searching blind (2026-08-02)

The two gaps left open by this week's bar-resolution work.

**A portfolio can now be replayed on intraday bars.** Until now a book holding
any daily-signal strategy (MACD, RSI, or — since this week — ATR) was refused
intraday bars outright, because a portfolio replays one shared bar stream and
there was no way to give one strategy daily signals over it.

That turned out to be a smaller problem than it looked. Every strategy in a
portfolio replays the *same* stream; only the indicator **source** differs, and
that is already per-strategy because each carries its own periods. The machinery
to read indicators from a daily series had been there all along — the portfolio
simply never handed one over. It does now, so a portfolio behaves exactly like a
single-strategy mixed run: stops checked on 15-minute bars, signals from
completed daily ones.

Still refused, deliberately: a daily-signal strategy with **no** stop, trailing
stop or take-profit. There is nothing for the finer bars to resolve, so it would
pay for a second download and change no result.

**The optimizer no longer searches over daily-filled days.** It had the same
blind spot the backtest did: days a position was held after its symbol left the
top-N list were covered by daily bars, which resolve an exit only once a day —
so every config was judged on exits that couldn't fire when they really would
have.

It can't discover holdings per config (hundreds run, each holding different
names for different spans), so it probes once with your strategy as it stands —
the anchor every search grid is built around, and therefore close to everything
the search tries — fetches those days, and searches on the better data.

Building this turned up a crash that would have hit every scanner-replay search
whose cache was already complete. It's fixed, and covered by a test.

## Review pass: accurate warnings, readable line lengths (2026-08-02)

Two things caught while reviewing the week's changes.

**A warning named the wrong thing.** When a strategy can't be backtested on
intraday bars, the app said "this strategy uses MACD/RSI" — wording from when
those were the only two daily signals. Now that ATR counts as one, an ATR
scalper with no MACD anywhere was told it used MACD, sending you looking for
something that isn't there. The message now names what your strategy actually
uses ("the ATR stop", "MACD and RSI"), and in a portfolio it names which
strategy is responsible and points out that running that one on its own gets
the intraday replay a portfolio can't do.

**Explanatory text ran too wide.** Result cards deliberately use the full
window so tables and charts can — but the sentences between them inherited that
width, running past 200 characters a line, where the eye loses its place
tracking back. Prose in those cards is now capped at about 88 characters while
the tables beside it keep every pixel. Measured, not eyeballed.

## Held days now get real 15-minute bars, not a daily stand-in (2026-08-02)

Covering a held position's missing days with its daily bar stopped the replay
going blind, but it couldn't fix the *timing*. A daily bar resolves an exit once
per day, so a stop that was really hit at 11:00 gets settled at that bar instead
— and the capital and the position slot stay tied up in the meantime. Entries the
strategy would have taken with that freed slot never happen. The P&L was honest;
the schedule wasn't.

So the replay now goes back for the real bars. It runs once, sees which symbols
were actually held and for how long, downloads the 15-minute bars for exactly
those days, and replays again on the better data.

Why it has to work in that order: which symbols get held, and for how long, is a
property of the strategy — there is no way to know it before the replay runs.
Fetching intraday bars for every riser across the whole window up front would
download tens of times more than any single run uses, nearly all of it for
symbols the strategy never buys. Learning the holdings first keeps the download
bounded by what was genuinely traded.

It is paid once. The bars land in the cache, so re-running the same period reads
them offline — and the optimizer, which searches the same universe over the same
window, gets them for free.

The daily fill stays as the floor beneath this: if a download fails or a symbol
has no intraday data, the position is still marked and its stops still checked at
daily resolution rather than going unwatched.

## A held position no longer goes blind when its symbol stops rising (2026-08-02)

The other half of the flat-line problem, and the more damaging half.

The bar cache stores 15-minute bars **around the days a symbol was a top riser**,
because those are the days the scanner could have bought it. But a position
opened on the day a symbol rose can still be open weeks later, long after that
symbol dropped off every list — and for all those days the replay had no bars for
it at all.

With no bars the position was invisible: no price to mark it at, so it kept the
last one it saw, and no bar to check exits against, so its **stop-loss and
trailing stop could not fire**. It ran unmanaged until the symbol happened to
rise again. That is what produced the flat line and the cliff.

How wrong that could be: in a test where a position falls 30% after its symbol
leaves the list, the old behaviour reported the trade as costing **exactly
nothing** — frozen at the entry price, still open, no loss anywhere in the
result.

Those days are now covered by the symbol's **daily** bar, which the cache already
holds for the whole period at no extra cost. The position is valued at that day's
close and its stops are checked against that day's high and low — the same
fidelity a daily-bar backtest gives, on those days only. Days that do have
15-minute bars are untouched, so nothing is downgraded.

Results say how much of the run this applied to ("1,240 symbol-days were checked
at daily resolution, not 15-minute"), because it changes how finely the stops
were tested and that shouldn't be buried.

**This will change your numbers, and mostly for the worse.** Losses that were
hidden behind a frozen price now appear, and stops now fire where they always
should have. That is the result being correct, not the strategy getting worse.

## A flat line on the equity chart could be missing data (2026-08-02)

A backtest showed the strategy line going perfectly flat for six weeks and then
dropping off a cliff in one step, while the market line kept moving normally.

Neither the flat part nor the cliff was real. **There were no bars for those
weeks at all.** The equity chart is built from days that actually had price data,
so a gap isn't stored as a flat stretch — it's simply absent, and the chart draws
one straight line from the last day before it to the first day after. The
"sudden drop" is the entire missing period's move arriving at the first day data
returns, because anything held was carried at its last known price the whole
time.

The more serious half: **stops cannot fire without bars.** A trailing stop or
stop-loss that would have closed a position during the gap never got the chance,
so the run reports losses the live engine would have cut. A result with a hole in
it isn't a pessimistic result — it's an invalid one.

Backtests now detect these gaps and say so plainly, naming the exact dates and
how many days are missing, with the explanation above. Weekends and long weekends
are not flagged for stocks; crypto trades every day, so any skipped day there is
a real hole.

Where the gaps come from: scanner replay only caches bars around the days a
symbol was actually a top riser, so a stretch of history with no cached
mover-days has nothing to replay. The warning points at the sweep that fills it.

## The optimizer now tells you when it's repeating itself (2026-08-01)

The out-of-sample split is the optimizer's one real defence: the last ~30% of the
window is history the search never saw, so its score there is an independent
result. That guarantee holds **exactly once per slice of history**.

Optimize a strategy, save the draft, then optimize *that draft* over the same
period, and the guarantee is quietly gone. You are now choosing settings while
already knowing how they scored on the held-out portion — so it isn't held out
any more. After a few rounds that slice has effectively seen thousands of
configurations, while the app keeps printing a confident number beside them.
Nothing could see this happening, because each draft was just another strategy.

A draft saved from a search now records **what it was searched from and over how
many days**. Every later run walks that chain and says which generation it is:
"Generation 3: this strategy's line has already been through 2 searches", with a
plain explanation of why the number above it is no longer independent.

It also names the thing people expect to reset it but doesn't: **changing the day
count is not fresh data.** Every window ends today, so a 180-day window sits
entirely inside a 200-day one. Changing the **symbols**, or waiting for time to
pass, is what actually buys history the strategy hasn't already been fitted to —
and forward paper trading is the only test that can't be spent.

Existing strategies have no ancestry recorded, which reads as generation 1. That
is the honest default: nothing knows what was done before today.

## The optimizer now searches around your own settings (2026-08-01)

Until now every setting was searched against a hand-written list of values —
trailing stop tried 2, 3, 4, 5, 6, 8, 10 and so on. Three problems with that,
all fixed by one change.

**The steps were scale-blind.** Moving from 2 to 3 is a 50% change; moving from
8 to 10 is 25%. So the search had its *coarsest* resolution exactly where a
setting is most sensitive, and its finest where it barely matters.

**Your own setting usually wasn't on the list.** If your trailing stop was 3.5%,
the search tried 3 and 4 and never 3.5 — so it never actually evaluated the
strategy you were running, and "the winner beat your setting" was a comparison
nobody had run.

**Every new setting needed its own hand-picked list**, argued from scratch each
time.

Now every setting is searched **relative to what it is now**: four steps up and
four steps down, each step the same percentage. At the default 15%, a 2%
trailing stop is tried at 1.14, 1.32, 1.51, 1.74, **2.00**, 2.30, 2.64, 3.04 and
3.50. Your value is always among them, exactly. A new **Step size** control
offers ±10% (fine), ±15% (default) and ±25% (wide) — it changes how far the
search reaches, not how many values it tries, so widening it doesn't quietly
enlarge the search space.

**Two consequences worth knowing.**

*It only tunes settings you've switched on.* A take-profit of 0 means off, and a
percentage step from zero is still zero — there's nothing to anchor on. The
search won't turn a rule on for you, or guess a starting value for one. Switch it
on with any number and the next search will tune it. This is the same principle
already applied to RSI, MACD and ATR, now applied everywhere.

*It's a local search.* It refines the strategy you have; it can't discover that a
completely different setting is better. At ±15% it reaches ×0.57 to ×1.75 of each
value. To travel further, run the search again on the resulting draft — each run
re-anchors on the new values, so repeated runs walk.

## Missing 15-minute bars are now fetched automatically (2026-08-01)

Scanner replay only uses intraday bars when they cover **every** name in the
mover set, so one uncached symbol quietly demoted a run to daily bars — where a
stop can only trigger at the close. The fix was a trip to Settings to run a
sweep, which is a strange thing to ask of someone who just pressed **Backtest**.
The app knows exactly which bars are missing, so it goes and gets them.

Press Backtest (or run the optimizer) and any missing 15-minute bars for that
window are downloaded as part of the run, with live progress, then cached. It
happens once per period; every later run over the same window reads from the
cache. The download is limited to the window being tested — not the whole
history the cache has ever known.

**A related trap is fixed too.** The sweep used to record progress by DAY, which
was safe only while it was the only thing writing intraday bars. Ordinary
backtests cache the bars they fetch as well, so a single incidental symbol could
mark a whole day "done" — and since replay needs full coverage, the cache could
sit one symbol short of usable **permanently**, because every later sweep skipped
that day too. Progress is now tracked per symbol per day, so a partly-filled day
costs one request for the remainder instead of being written off.

If the download fails, the backtest still runs on the daily bars already cached
and says what happened; whatever did arrive is kept, so re-running continues
where it stopped rather than starting over. The manual sweep in Settings is still
there for pre-warming a large window before you start experimenting.

## ATR strategies were being tested on the wrong bars (2026-08-01)

Two changes, one of which is a real correctness fix rather than a refinement.

**Finer ATR steps where they matter.** The ATR stop is now searched across 1.0,
1.25, 1.5, 1.75, 2.0, 2.5, 3.0 and 4.0. The spacing is deliberately uneven —
quarters at the tight end, halves through the middle. With even steps the
*relative* change shrinks as you climb (1.0→1.5 widens the stop by 50%, 3.0→3.5
by 17%), so equal spacing would be coarsest exactly where the stop is most
sensitive. Finer than this isn't earned: the stop is a multiple of a 14-day
average that itself moves several percent a day, so separating 1.5× from 1.6×
over a few months of history is fitting noise — and every extra value makes a
lucky in-sample winner easier to hit.

**ATR wasn't being treated as a daily indicator.** The app knew that MACD and RSI
are computed from daily bars and must be backtested accordingly. ATR is exactly
the same, and more sharply so — a "14-period ATR" measured on 15-minute bars
covers three and a half *hours* of range instead of fourteen days, so it comes
out a fraction of the real figure and every stop built on it lands far too tight.
But ATR was missing from that rule, with two consequences:

- An ATR strategy was locked to daily bars, where a stop can only trigger at the
  daily close. A 2% trailing stop looks nearly free under those conditions, when
  in reality it would fire constantly. That undercut the whole ATR search added
  earlier today: the multiplier is a *price-triggered* stop, and it was being
  scored on a replay that could barely trigger it.
- Scanner-replay strategies had no route to daily bars at all, so they were stuck
  with one resolution: daily (correct ATR, unrealistic stops) or intraday
  (realistic stops, ATR measured over hours). This affected the **backtest** as
  well as the optimizer.

Both now run **mixed resolution** — signals from the daily series, entries and
exits replayed on 15-minute bars — which is what MACD and RSI strategies have
been getting. Scanner replays also load daily history reaching back before the
window, so the indicator is alive on the window's first day instead of dead for
its first weeks.

**Expect different numbers.** ATR strategies backtested or optimized before this
were scored against stops that couldn't fire properly. The new results are
lower-flattering and more honest.

## Optimizer results now show before and after (2026-08-01)

"Winning settings" used to be a bare list of numbers, which left the most useful
question unanswered: *what would actually change?* A proposal of 2% trailing stop
reads very differently when you're already at 2%.

Each searched setting now shows your current value next to the proposed one, with
a count at the top ("2 of 4 settings differ"). Settings the search agreed with are
still listed, marked **unchanged** — the search confirming what you already had is
a real result, and hiding those rows would make it look like the setting was never
tested.

The "before" comes from the strategy the search actually ran against, not from
whatever is on screen afterwards, so editing the strategy later can't quietly
rewrite history and make the search look like it proposed something it didn't.

One honest caveat is surfaced rather than glossed over: the search tries a coarse
set of values, so if your current setting sits between two of them (say 3.5% when
it tries 3.0 and 4.0), it says so. Your value was never tested directly, and
"the search picked 4.0 over your 3.5" would be a comparison nobody ran.

Nothing is colour-coded by direction — a wider stop isn't "bad" and a tighter one
isn't "good", so a red/green verdict the search never made would be misleading.

## Why the new ATR knob wasn't showing up (2026-08-01)

The ATR search shipped earlier today, but running it still showed no ATR
recommendation. Two separate faults, one visible symptom.

**Your browser was running the previous UI.** `index.html` is the only unhashed
file in the build, and it names the JavaScript bundle. It was served with no
caching instructions at all, which does NOT mean "don't cache" — browsers fall
back to a guess based on the file's timestamp (the container build time), decide
it's fresh, and reuse the old shell. The old shell then loads the old bundle from
the browser's own cache, so an updated container quietly runs the **previous UI**
against the new backend. There's no error and no version warning: a feature you
just installed simply isn't there. That was visible in the results table — the
"Stop" column was blank, because the new backend had correctly stopped searching
the fixed stop-loss, but the old UI had no column to show the ATR stop it
searched instead. The shell is now marked never-cacheable; the bundles keep
normal caching, since their filenames change when their contents do. **One hard
refresh (Ctrl+Shift+R) is needed to pick up this fix** — after that, updates land
on their own.

**The results table had fixed columns.** Even on the current build it always
showed "Stop" and never "ATR stop". The two are mutually exclusive — an ATR
strategy doesn't search the fixed stop at all — so the table now shows whichever
one was actually searched.

## The optimizer now tunes your ATR stop (2026-08-01)

Running a search on a strategy that uses an **ATR stop** produced no
recommendation for it — and, worse, quietly wasted the search on a setting that
does nothing.

When the ATR stop is on, it **replaces** the fixed stop-loss (the app now says so
in the strategy editor). But the optimizer still searched `Stop-loss (%)` across
six values, none of which could change a single result. It then reported a
confident "best" stop-loss beside the settings that do matter, and the plateau
chart for it was pure noise — easy to read as "the stop doesn't matter for this
strategy", which is close to the opposite of the truth.

The search now includes **ATR stop (× ATR)** whenever a strategy uses one, across
1.0–4.0, and drops the fixed stop-loss from the search for those strategies since
it can't affect anything. That follows the rule the optimizer already applied to
RSI and MACD: tune the factors you're actually using.

Your ATR **period** and **risk-per-trade sizing** are left exactly as you set
them — the search tunes how wide the stop sits, not how volatility is measured or
how positions are sized.

## The chart stopped jittering under the cursor (2026-08-01)

Sweeping the mouse across the comparison chart made the whole page jump. Not a
rendering glitch — a feedback loop:

1. Hovering a busy day grew the trade panel from 3 lines to 12 (compare mode
   lists both strategies).
2. That moved everything below it, and the page reflowed under the cursor.
3. The chart shifted, so the pixel you were pointing at became a **different
   day** — with a different trade count, which resized the panel again.

Measured at **204 pixels** of movement per hovered day. The panel now has a fixed
height, which takes it to **zero**. A minimum/maximum range wasn't enough — that
still left 100px, and any variability at all keeps the loop running.

No fixed height works, though: an ordinary day needs ~121px and a busy
comparison day (both strategies, a dozen exits) needs three times that, so any
constant either hides the busy case behind a scrollbar or wastes half a screen
on the quiet one. Two attempts did exactly that.

Instead the panel **grows to the tallest day you've hovered and never shrinks
back**. It settles after the first tall day and then never moves again — no
scrollbar, no jitter — and resets when a new backtest runs so a big comparison
doesn't leave a permanent gap under a small one.

## Benchmark lines keep their colours everywhere (2026-08-01)

**SPY is green and BTC/USD is orange**, on every chart. The backtest drew its
"broad market" line green whatever the symbol, so a crypto run showed BTC in the
colour the dashboard uses for SPY — the same line meaning different things
depending on which page you were on.

Buy-and-hold of the *tested* symbols also had orange, which collided with BTC on
every crypto backtest. It now has its own colour, so the five lines you can see
at once — two strategies, the broad market, buy-and-hold, and your equity — are
all distinguishable.

It's the same rule the readout strip above the chart already followed: its height
is constant so the chart never moves. The panel below was left free to grow,
which was survivable until compare mode doubled how much it could contain.

## Compare-mode trade colours now mean something (2026-08-01)

On the comparison chart, every sell in the hover panel was red — including the
ones that made money, with **+$18.61** sitting in the same red line contradicting
itself. The dashboard and the trade tables were fixed for this a while back; the
backtest chart never was.

Now, matching everywhere else: a **sell takes the colour of what it made**, and a
**buy stays neutral** because it has no result yet.

Compare mode gains the other half you'd expect: each **strategy's name is tinted
with its own line colour**, so on a day where both strategies traded you can see
whose trade each row was without reading the names. Colour never means two things
at once in the same entry — the name says *who*, the number says *how it went*.

## Scanner replay ignored your scanner settings (2026-08-01)

TRUMP/USD was on the **never trade these** list, and a backtest kept buying it.
SHIB/USD sat at $0.000009 against a $0.05 price floor, and it was traded too.

The historical "today's risers" are reconstructed once and cached, and the
filters were applied only at that moment. Anything you changed afterwards — a
symbol added to the exclude list, a price or volume floor raised — never reached
the replay. So the backtest was trading names the live engine is configured never
to touch, and reporting a result for a strategy you couldn't actually run. Worse
than a wrong number: a plausible one.

The exclusion had a second problem underneath. The scanner config holds
**TRUMP/USD** (what you typed) while the bar cache holds **TRUMPUSD** (what
Alpaca's bars endpoint returns), so even a correctly-placed check would have
matched nothing. Symbols are now compared with the slash removed.

Every scanner filter is re-checked when the replay reads its universe, so
changing a setting takes effect on your next backtest with **no re-sweep**. Sweeps
also stop storing banned names in the first place. Both the backtest and the
optimizer read the live config.

## Wider layout, and Journal moved next to Dashboard (2026-08-01)

The app was capped at 1080px, which on a 1920 monitor used barely half the
screen. That number came from typography — it's roughly the width at which a
paragraph stays comfortable to read — but QT is mostly **tables and charts**,
and those were being squeezed to protect prose that takes up a small share of
the page.

The shell now goes to 1600px (about 85% of a 1920 screen), with the extra room
going where it helps: **output — tables, charts, result panels — runs the full
width. Input pages keep a comfortable ~1030px card**, contents filling it edge to
edge.

That second half took two tries to get right. Letting the form stretch across
1600px put "Spread cost" 800 pixels from "History". Capping the *text* instead
was worse — a narrow column of prose inside a full-width bordered card, with half
the card empty and framed. Bounding the **card** is the answer; everything inside
then fills it naturally.

Wider than 1600 isn't offered at all: past that the eye travels too far across a
table row to keep a value with its heading.

**Journal now sits second in the menu, next to Dashboard.** Between them they're
"what is happening" and "what happened" — the two you flip between most. The
rest are configuration and research.

## The journal's "All" view hid every actual trade (2026-08-01)

Force-sell a position and it vanished from open positions, showed as sold at
Alpaca — and didn't appear in the journal. It was there, but only under the
**Trades** pill; the **All** view showed nothing but rejected candidates.

Two faults with one symptom:

- Rows were ordered by **creation**, so a position opened last week and sold a
  minute ago sorted as a week old.
- **All** applies no filter, and the engine logs *hundreds* of rejected
  candidates a day. Those filled the row cap completely, so no executed trade
  survived to reach the browser at all.

The journal is now ordered by **most recent activity** — a sale sorts to the top
the moment it happens, whenever the position was opened. The page opens on
**Trades** rather than All, because a journal should open on what happened and
rejections are a debugging view. And when the list is cut short it says so,
instead of a truncated page reading as "this is everything".

## In-app confirmation dialogs (2026-08-01)

"Force exit" used the browser's own confirm box — which puts your hostname above
the message, can't show the numbers in a readable layout, and places the buttons
wherever the browser likes.

It's now a proper dialog that matches the app: the position's symbol, size,
owning strategy, entry, current price and unrealized P&L laid out as facts, one
line about what can't be undone, and a red **Sell at market** button.

Deliberately **no typed confirmation**. Force exit is an escape hatch — you reach
for it when you want out *now* — and friction on an escape hatch costs real
money. Typing a phrase stays reserved for the genuinely catastrophic (enabling
leverage), where diluting it would be the real risk. The safeguards here are that
the numbers are in front of you, **Cancel** holds the keyboard focus so a
reflexive Enter cancels rather than sells, and Escape or a click outside backs
out.

## Backtests now charge crypto trading fees (2026-08-01)

QT recorded no fees anywhere — every P&L figure was gross. For US stocks that's
almost right: Alpaca charges no commission, and a sell carries a few cents of
regulatory fees not worth modelling. **Crypto is not free.** Alpaca charges
0.15–0.25% per side at the entry volume tier, so a round trip costs roughly half
a percent, and a strategy taking 1–3% moves several times a day hands over a
serious share of its edge.

Crypto backtests now charge 0.25% per side by default and report what it took.
On a test strategy doing 22 round trips, the same run went from **+$308 to
+$195** — **$111 of fees, 37% of the gross profit**. That difference was
previously invisible, and it's the kind that decides whether a busy strategy is
actually worth running.

The fee is charged as cash on each side, not as extra slippage — a commission is
a percentage of the notional, so treating it as a price adjustment would flatter
big positions and punish small ones. It also has to be affordable: an entry now
needs the fee as well as the notional in cash.

Stock backtests are unchanged, and say so explicitly rather than leaving a blank
that reads as "unknown".

**Still not recorded: fees on actual paper/live trades.** Alpaca reports them
through its Activities API and only posts them at end of day, so they can't be
attached at the moment of the fill — that needs a reconciliation pass. Worth
knowing that the dashboard scoreboard is already honest about this, because it
plots the broker's own equity, which has the real fees taken out. It's the
per-trade P&L in the journal that's still gross.

## Cost and value columns, and a column picker (2026-08-01)

"How much is actually in this position?" meant multiplying quantity by entry
price in your head. Both tables now show it directly.

**Open positions** gains **Cost** (what you put in) and **Value** (what it's
worth now) — both were already being calculated on the server and simply never
displayed.

**The trade journal** gains **Cost** (what went in) and **Proceeds** (what came
back). A sell's P&L is the difference between the two; seeing both sides shows
the size of the bet, not just its outcome. A rejected row leaves them blank
rather than showing $0.00 — nothing was spent, and a zero would read as a free
trade.

Both tables get the same **Columns ▾** menu the watchlist has, remembered per
browser, so you can hide what you don't want. The watchlist now shares that
implementation rather than keeping its own copy.

## The scanner now says what it filtered out, and why (2026-08-01)

The scanner explained itself only when the list came back **empty**. A short list
— three crypto rows when you know a dozen coins are moving — said nothing, which
reads as a broken scanner when it's usually one of your own floors doing exactly
what you set it to.

Under every list it now prints the tally: *"Filtered out 28 below your $0.50 min
price · 11 below your $1,000 min $ volume."* Every reason names the setting that
caused it, so it points at the field in Filters rather than leaving you to check
four numbers against each price by hand.

And when more symbols pass than there's room to show, it says that too:
*"Showing the top 10 of 23 that passed your filters — the rest moved less and
are below the cut."*

## "Allow fractional shares" doesn't mean anything for crypto (2026-08-01)

The execution toggle read **"Buy & sell at market price (allow fractional
shares)"** on every strategy, but crypto is always bought in fractions — you get
0.0016 BTC whether it's on or off. Half the label described nothing.

The engine was right; only the wording was wrong. On a crypto strategy the
checkbox now reads simply **"Buy & sell at market price"**, with a line saying
what it actually changes there: the order type. A market order fills immediately
at whatever price is available; the default limit protects the price but can sit
unfilled on a fast move.

Stocks keep the full label, because for them the fractional half is the whole
point: with it off, a $100-per-trade budget buys **zero** shares of a $400 stock
and the buy is skipped entirely. With it on, it buys a quarter of a share.

## Two strategies can hold the same symbol (2026-08-01)

Until now the whole account held at most one position per symbol: whichever
strategy bought first owned that name and every other strategy was locked out of
it. That's the safe default and it stays the default — but two strategies with
genuinely different reasons to own a stock is a real book, and the rail made it
impossible.

Each strategy now has an opt-in: **"Let this strategy hold a symbol another
strategy already holds."** Off everywhere until you turn it on. It still won't
let a strategy stack a second position on one it already holds — that's
scaling-in, a different feature — and when it does block you, the reason now says
which of the two rules stopped it.

**The wash-sale guard and the cooldown after a loss stay account-wide**, whatever
this is set to. Those protect the whole portfolio (the tax rules count the
account, not your strategies), so a per-strategy exemption would defeat the
point. Tests pin that specifically.

### The part that had to be fixed first

The broker reports **one net position per symbol**, so once two strategies can
hold the same name, matching a position to a trade by symbol alone stops working.
Two failures were waiting:

- An entry we recorded but never confirmed adopted the broker's **whole**
  position. If one strategy held 5 and another's entry was unconfirmed while the
  broker showed 8, that second trade would have claimed all 8 — and the journal
  would then total 13 against a real 8.
- "In sync" meant only "a position exists", so any drift between what QT thinks
  it holds and what the broker actually holds went unnoticed.

Reconciliation is now quantity-aware: it adopts the broker's figure only when a
single trade owns the symbol, and it checks that the open trades for a symbol
**add up** to the broker's position, reporting a mismatch to the audit log and
Slack. It never auto-corrects one — it can tell that the totals disagree, but not
which strategy is wrong, and guessing would either invent shares or write off
real ones.

## Force exit a position by hand (2026-08-01)

Every open position on the dashboard now has a **Force exit** button: sell it
right now, at market, ignoring whatever the strategy's exit rules would have
waited for.

It sells at **market**, deliberately. The engine's normal exit is an escalating
marketable limit, which protects the price but can sit unfilled — and a button
labelled "force exit" that might not fill would be lying to you.

It closes **one position**, not every holding of that symbol. If two strategies
hold the same name, the other one is untouched; it didn't ask to be out.

Because it's immediate and irreversible, it asks first — naming the symbol, the
size, which strategy holds it and where the P&L currently stands, since "are you
sure?" on its own is a question you can't actually answer. If the broker rejects
the order you're told, and the position stays open rather than being marked
closed on a sale that never happened.

## The Save button says what it does (2026-08-01)

It read **"Save (creates new config version)"** on every edit — including one
where you'd only typed a note, which creates no version at all. It was also the
reason the row jumped: when the label became "Saving…" the button shrank by a
third and every button beside it slid left, right at the moment you're watching
to see whether the click registered.

The button now says **Save** (or **Create strategy**), and the consequence moved
to a line above it that updates as you type:

- *Saving creates a new config version. Trades already made keep pointing at v7,
  so past results stay honest.*
- *Only your notes changed — no new config version.*
- *No changes yet.*

Which is more useful than the old label ever was: you can see whether you've
actually changed a setting before you commit to it. The button also holds its
width, so nothing moves while it saves.

## Notes on a strategy (2026-08-01)

Every strategy now has a freeform notes box: what you were testing, what a
backtest suggested, what to try next. Yours alone — the engine never reads it.
Saved notes appear on the strategy's expanded row, so you can read them without
opening the editor, and line breaks are kept as you typed them.

One thing worth knowing: **writing a note does not create a new config version.**
Config versions exist so every trade in the journal points at the exact settings
that produced it. A note changes no behaviour, so minting a version for one would
put a "v124" in your history for a change that altered nothing. Change a real
setting and a version is still created, exactly as before; change both at once
and you get one.

## A rate limit no longer kills a long run (2026-08-01)

A 500-day comparison backtest died partway through with *"Bar download failed
(429): too many requests"*. Alpaca's free data plan allows 200 requests a
minute, and a comparison — two strategies, hundreds of days, fetched in pages —
can brush against that. A 429 means "wait a moment", but there was no retry at
all, so a job that had already run for minutes threw the work away.

Reads now wait and try again: up to four attempts, honouring Alpaca's own
`Retry-After` when it sends one and otherwise backing off 1s → 3s → 8s. The same
applies to transient gateway errors. If it still can't get through, the message
now says what to do about it instead of just naming the limit — shorten the
period, use fewer symbols, or run the two strategies one at a time, noting that
bars already downloaded are cached so a re-run asks for far less.

**Orders are deliberately not retried.** Retrying a read costs a moment;
retrying an order submission after an ambiguous response is how one intent
becomes two positions. The retry lives only on the read path, and there's a test
that fails if anyone ever tidies the two together.

## The optimizer searches the strategy's own universe (2026-08-01)

The backtest was locked to a strategy's universe a while back — you test the
strategy, so you test what it trades. The optimizer had kept its own symbol
picker and a scanner-replay toggle, which is the same problem in a worse place:
tune a basket rotator against three hand-picked names and the settings are
fitted to those three, then handed to a strategy that trades a different pool.
That's the exact overfitting the out-of-sample split exists to catch, arriving
through the front door.

The picker and the toggle are gone. The optimizer now shows the strategy's
universe read-only, the same chips the backtest shows, and a scanner strategy is
searched against its real day-varying universe automatically because that *is*
its universe.

The server decides this, not the page — the endpoint is reachable directly, so a
posted symbol list is ignored rather than merely hidden. Tests cover both.

One thing this makes visible rather than hides: if a strategy trades a single
symbol, the optimizer now says so plainly, because a search fitted to one name's
history rarely survives contact with another.

## Crypto backtests now measure a day the same way everything else does (2026-08-01)

Reviewing whether the optimizer handles crypto properly turned up the opposite
of the expected answer: **the optimizer was right, and the plain backtest was
wrong.**

Crypto has no trading session. It runs 24/7, its daily bars are stamped
midnight UTC, and "up 3% today" means over the last 24 **hours** — not since
some calendar midnight. The live engine, the scanner, the optimizer and the
portfolio backtester all worked that way. The single-strategy backtest only did
when a run happened to be mixed-resolution; otherwise it fell back to the stock
convention.

That mattered more than it sounds. On the same crypto bars, the day-gain that
`Min gain today` filters against read **1.54%** under the old rule and **3.69%**
under the correct one — so the optimizer could tune a strategy against one
definition of a day, and the backtest would then grade it against another.
Two more consequences of the same flag: the intraday VWAP reset at midnight New
York instead of midnight UTC, and every crypto *daily* bar was filed a day early
(00:00 UTC is 8pm the previous evening in New York).

Crypto backtest results will move. They were being measured against the wrong
yardstick; they are now measured against the one live trading uses.

Nothing changes for stocks.

## One day boundary everywhere: midnight New York (2026-08-01)

QT had two different ideas of when a day starts. The trading engine's daily
counters — the trade-rate limit and the daily-loss switch — reset at **midnight
ET**. But everything that *reported* on the trading (the scoreboard's rows, the
trades listed on them, and the daily-contribution chart) bucketed by the **UTC**
date.

During US market hours the two agree, which is why it went unnoticed. Crypto is
where it bites: a position closed at 21:00 ET is already "tomorrow" in UTC, so it
appeared on the next day's bar while the engine's own counters still called it
today.

Everything QT reports about its own trading now rolls over at midnight New York,
using a proper timezone rather than a fixed offset, so it stays right across
daylight saving.

Deliberately left alone: **market data keeps the vendor's convention.** Alpaca
stamps crypto daily bars at 00:00 UTC and the movers cache is keyed to match —
re-bucketing those to ET would put our records a day out from the data they were
built from. Vendor stamps keep vendor time; our own bookkeeping is ET.

One visible consequence: an equity snapshot taken in the evening used to open
the next day's row hours early. It now lands on the day it belongs to.

## Trade tables: the same colour rule as the charts (2026-07-31)

The charts stopped using green and red for buy-versus-sell, but the trade tables
hadn't caught up — every **Bought** was green and every **Sold** was red, so an
exit that made $12.32 was printed in the same colour as one that lost $1.83, with
the correct figure sitting right beside it in the P&L column.

Now, in both the backtest trade log and the live journal:

- **Bought** is neutral. A buy has no result yet.
- **Sold** takes the colour of what it made — so the Action and the P&L always
  agree.
- **Rejected** keeps its warning colour. That one *is* a status, not an outcome.

## Server errors now identify themselves (2026-07-31)

"HTTP 500 — Internal Server Error" is what FastAPI says when something breaks
unexpectedly. It's true and completely useless: the actual error is in the
container log, mixed in with everything else, with nothing to search for.

Every unexpected 500 now carries a short reference:

> Something went wrong on the server (ref a3f9c2). The full error is in the
> container log — search it for 'a3f9c2'.

The same reference is written next to the full traceback in the log, so one
occurrence can be tracked down with a single search instead of guesswork. The
internal message itself is deliberately *not* shown in the browser — the
reference is for correlating, not for shipping stack traces to the UI.

One specific case is now separated out. SQLite allows only one writer at a time,
so a save that lands while the trading engine's minute tick or a sweep is writing
can be refused. That's **transient** — it works on retry — but it arrived as the
same anonymous 500 as a real bug. It now says so plainly, including that nothing
was saved, so you're not left wondering whether the edit half-applied.

## The basket sweep now reports progress like a backtest (2026-07-31)

The sweep drew a progress bar but sat behind a button that just said
"Sweeping…", while a backtest showed a spinner, the phase it was in and a
running clock. Three long jobs, three different answers to "is this still
working?".

All three now use the same status line — spinner, the phase the server reports,
a percentage where one is knowable, and elapsed time. The sweep says which
basket it's on out of how many; the parameter search says how many combinations
it has tried.

The clock reads from the **server's** start time rather than the browser's, so
reloading the page in the middle of a ten-minute sweep no longer restarts it at
zero.

## Chart markers stop pretending to be profit and loss (2026-07-31)

The buy and sell triangles on every chart were green and red — the same two
colours that mean *gain* and *loss* everywhere else in the app. A green triangle
looked like a good trade and a red one like a bad one, when all they ever meant
was "bought here" and "sold here". A buy has no result to report yet, and a day
holding several buys and sells has no single outcome to colour.

Buy versus sell is now carried by **shape and position**: a filled triangle
pointing up, above the line, is a buy; a hollow triangle pointing down, below the
line, is a sell. Colour now says **which line the trade belongs to** — which is
the thing you genuinely couldn't tell before when comparing two strategies on one
chart.

Applied to both the performance chart and the symbol price chart, so the two
don't teach different vocabularies.

## Every trade reason now shows what it was measured against (2026-07-31)

The exit reasons had drifted into different styles. Some told you everything —
*"ATR stop-loss: -5.42% ≤ -5.16% (1.5× ATR 3.44%)"* — and some told you half:
*"trailing stop: 8.54% off high 818.6700"* named the drop but not the setting it
breached, leaving you to remember your own configuration and do the arithmetic.

They now share one shape — **what happened, the bar it crossed, and where that
bar came from**:

| before | after |
| --- | --- |
| `trailing stop: 8.54% off high 818.6700` | `trailing stop: 8.54% ≥ 6% off high $818.67 (stop $769.55)` |
| `price 123.4567 fell below VWAP 124.0000` | `price $123.46 fell below VWAP $124.00` |
| `MACD turned bearish` | `MACD turned bearish — daily line crossed below its signal` |
| `flatten before market close` | `flatten before market close — no overnight exposure` |
| `up 5.95% today, MACD bullish` | `up 5.95% today (min 3%), MACD bullish` |

Prices are formatted as money throughout, with enough decimals to stay honest on
a sub-dollar mover — `$0.4382`, not `$0.44` and not `0.4382`. Thresholds print
consistently too, so you no longer see `-5.0%` in one reason and `6%` in the
next for the same kind of setting.

This lands everywhere at once: the live journal, Slack alerts, the backtest trade
log and the optimizer all read from the same two functions that decide the
trades, so there is no second copy to drift.

## The stop-loss box now tells you when it isn't the stop (2026-07-31)

If the **ATR stop** is switched on, it *replaces* the fixed stop-loss — the hard
stop becomes the multiplier times each symbol's own daily ATR, recalculated
every tick. That has always been how the engine works, but the editor showed a
stop-loss box with a number in it that wasn't the rule being enforced, and the
ATR knob that overrode it sits inside a collapsed **Advanced** section. So a
strategy could read "stop 2%" while actually stopping out at 6%.

With the ATR stop on, the stop-loss field is now greyed out and relabelled
*"replaced by the ATR stop"*, with a note under it spelling out the real level,
worked through with examples (at 1.5× ATR, a symbol moving 1% a day stops out
near 1.5%; one moving 4% a day, near 6%). It also says the two things people ask
next: the fixed percentage stays as the **fallback** for when ATR can't be
computed, so a position is never left without a stop; and the **trailing stop is
unaffected** — the two are independent and whichever fires first sells.

The strategy list had the same problem in miniature, summarising a strategy as
"trail 6% · stop 2%" when ATR was governing. It now reads "stop 1.5×ATR".

## The chart hover panel now says what each thing is (2026-07-31)

A busy day ran everything together into one unlabelled stream — twenty buys and
sells behind bare arrows, followed by "3 strategies:" and some percentages, with
nothing saying which was which or what the percentages measured.

It now reads as sections:

```
2026-07-30
▲ Bought 13   ACN @ $165.15   ADA/USD @ $0.16   C @ $130.06   …
▼ Sold 7      ACN @ $164.52 −$0.95   AON @ $362.03 −$18.70   …
─────────────────────────────────────────────
Day −0.28%    realized, by strategy:  Banking Sector −0.19%   …
```

Buys and sells get their own labelled row with a count. The day's move leads its
own line, separated by a rule, so trades and contributors can't be mistaken for
each other — and the label finally says what those numbers are: **realized**
P&L per strategy, which is why they don't always add up to the day's move (open
positions move the line too, and aren't realized until they're sold).

One thing that was quietly backwards: a sell was always printed red, because it
was a sell. A profitable exit therefore looked like a loss. Sells are now
coloured by what they made.

## Every buy now records where it ranked (2026-07-31)

A journal entry read *"up 2.17% today, MACD bullish; all rails passed"* whether
the bot had bought the strongest name in the basket or the twenty-fourth one —
the last thing standing after everything above it was already held or failed the
rules. Those are very different trades and they looked identical.

Buys, blocked entries and skipped candidates now say **where the symbol placed**:
*"up 2.17% today, MACD bullish, ranked #24 of 25 by momentum today; all rails
passed"*. The strategy's last-run table gains a **Rank** column showing the same
thing for every candidate it looked at.

This is worth reading when a strategy that allows only a few positions keeps
buying from the tail of its own list. The engine already takes candidates
strictly best-first, so a low rank isn't the bot ignoring the leaders — it means
every stronger name was already held or didn't pass the entry rules. Now you can
see which.

## Strategy contributions: unrealized P&L column (2026-07-31)

The table showed each strategy's **realized** profit and a bare count of open
positions. It now also shows **unrealized P&L** — what those open positions are
up or down right now, marked to live prices.

The two are shown side by side and never added together, because they aren't the
same kind of money: realized is locked in, unrealized moves with every tick and
isn't yours until you sell.

One distinction the column is careful about: **a missing price is not a
break-even price.** If a quote can't be fetched, that strategy shows "—" rather
than "$0.00" — the two look identical on screen but mean opposite things. A
strategy holding nothing genuinely shows $0.00. If only some positions could be
priced, the figure is marked with an asterisk and a note says the total is a
floor, not the whole picture.

## The scoreboard said "no trades this day" every single day (2026-07-31)

Hovering any day on the dashboard scoreboard reported **no trades that day** —
including days the bot plainly traded. It wasn't reading the trades and getting
them wrong. It had never been given any trades at all: the chart component
treats "no trades supplied" and "no trades happened" as the same thing, so a
caller that passed nothing got a confident denial on every date.

Two fixes, because either alone leaves a trap:

- The scoreboard now sends the day's actual **buys and sells**, so hovering
  shows what was bought or sold and for how much. They're matched to days on the
  server, using the same UTC day the equity points use — done in the browser, an
  evening trade would slide onto the neighbouring day and be blamed for the wrong
  move. They're scoped to the same broker account as the line, and shadow-mode
  trades are excluded, since those never touched this equity.
- The chart no longer claims anything about trades it wasn't given. "No trades
  this day" now means exactly that, and appears only when the day's trades were
  actually checked.

## Charts now name the date they're measured from (2026-07-31)

Every line on a backtest chart is rebased to zero on the **first day of the
window you tested**, so the same calendar date reads +0% in a 150-day run and
+22% in a 500-day one. Both are right; they have different starting lines. The
hover now says **"since <start date>"** next to the date, so two runs of
different lengths can't be silently read against each other.

Worth knowing when comparing runs: percentages measured from a common base don't
subtract. If SPY shows +22.36% on one date and +30.07% later, the return between
them is not 7.71 points — it's (1.3007 ÷ 1.2236 − 1) = **6.30%**.

## The last two bar downloads that skipped the cache (2026-07-30)

The local bar cache works the way it should — run a backtest once and the second
one reads history from disk, downloading only the days that have happened since.
Two paths were still going straight to Alpaca every time, though:

- **The portfolio backtest.** It fetches every symbol of every selected
  strategy — the heaviest download in the app — and re-downloaded all of it on
  every run.
- **The benchmark line.** A year of SPY, re-fetched for every single backtest,
  even though it's the same daily history the strategies already cache.

Both now read through the cache like everything else. The benchmark needed the
most care: cached daily bars are re-stamped when they're read back, so the risk
wasn't a slow run, it was the benchmark line landing a day off the equity curve.
There's now a test that the cached benchmark is identical to a freshly
downloaded one, and tests that a repeat backtest — single or portfolio —
downloads *nothing*.

Unchanged, deliberately: the live engine, the scanner and the watchlist always
fetch fresh. The cache never stores a bar whose period is still open, because a
half-finished price saved once would be served as fact forever.

## A running backtest now says what it's doing (2026-07-30)

Now that a long run happens in the background, the only sign of life was a
greyed-out button — and a frozen button looks exactly like a broken one. Beside
it you now get a spinner and the actual phase the server is in: **"Downloading
30 symbols of history…"**, then **"Replaying history… 47%"**, then **"Fetching
the SPY benchmark…"**, with the elapsed time alongside. The percentage is real,
counted off the bars actually replayed, and only appears for the replay — the
one phase whose length is knowable in advance. The clock is kept locally, so the
line keeps ticking between updates instead of freezing whenever one phase runs
long.

## Long backtests no longer die at 100 seconds (2026-07-30)

A 350-day backtest over 30 symbols ran for a few minutes and then failed with
**HTTP 524**. That code is Cloudflare's own: it waited 100 seconds for QT, gave
up, and closed the connection. The replay was fine — the *answer* had nowhere to
go. The 100-second limit is fixed and cannot be raised by any setting, so the
fix isn't a bigger timeout; it's not holding a connection open for minutes.

Backtests (single and portfolio) now run **in the background**: the browser
starts one, gets a ticket, and asks "done yet?" every second and a half. Every
request finishes in milliseconds, so there's nothing left for a proxy to time
out, however long the run takes. The Run button counts the elapsed time while it
waits — a slow run now visibly *is* slow rather than looking frozen.

One thing that had to change underneath: the replay is pure arithmetic over
every bar, and Python would otherwise do it *instead of* answering anything
else. Left as-is it would have frozen the trading engine's minute tick, every
other page, and the very "done yet?" checks — timing out on those instead. The
replay now runs alongside them.

Two smaller honesty fixes: a backtest cut short by a restart used to look like
one that finished with no result, and now says it was cancelled; and asking
about a run the server no longer remembers explains that it expired rather than
just saying "not found".

## Buttons that "did nothing" were failing with an invisible message (2026-07-30)

"Save & backtest" sometimes appeared to do nothing and then worked on the next
click; the **Run backtest** button sometimes did nothing at all. Neither was
random. Every page shows API errors with a check that treats an **empty message
as no error**, and the code that turned a failed request into an error could
produce exactly that — most reliably when the app is reached through a **reverse
proxy**, because HTTP/2 removed the text that follows a status code, leaving it
blank. A 500, a proxy's 502, or a gateway timeout on a long backtest all arrived
as an error with nothing to say, so the click looked ignored. Retrying "fixed"
it only because the next request happened to succeed.

Failed requests now always explain themselves: the app's own wording when it has
some, otherwise the status code — and specific advice for the two cases you're
most likely to hit. A **502/503/504** now says the server didn't answer in time
and that a long backtest or sweep can outlast a proxy's default 60-second
timeout. A **401** now says your sign-in expired and to reload. Form validation
errors, which used to stringify to `[object Object]`, now name the field.

Two related dead ends closed. If the strategy list failed to load, the failure
was swallowed *and* left the Run button permanently greyed out — indistinguishable
from a broken button; it now says what went wrong. And Run/Search no longer grey
themselves out when nothing is selected — they let the click through and tell you
to pick a strategy, because a disabled button explains nothing.

## Backtest trade log: one line per trade (2026-07-30)

The log's rows were folding onto two and three lines — `▲ Bought` broke after the
arrow, and `$558.7882 ×0.447397` broke between the price and the quantity — so 63
trades rendered about three screens taller than they needed to be. The data
columns no longer wrap and the reason column absorbs the leftover width. Prices
now adapt (`$558.79` for a normal stock, `$0.4382` for a sub-dollar mover) instead
of always showing four decimals, and fractional share counts lose the digits
nobody reads. Rows went from 89–107px to a flat 37px.

## Scoreboard: the −80% cliff was an account switch, not a loss (2026-07-30)

The dashboard's honesty meter showed the bot down **−80%** overnight. It never
lost that money: benchmark snapshots stored one equity row per day with **no
record of which broker account it came from**, and the chart measured every point
against the first row ever recorded. Swapping to a new paper account with a
smaller balance made the *step between two unrelated accounts* read as a
catastrophic trading loss (20k ÷ 100k − 1 = −80%). Because the row is keyed by
day, the new account also overwrote the old one's row for the switch day —
hence one sharp cliff instead of a gap.

Snapshots now record their account (trades already did), and the scoreboard
**scopes to the account you're actually trading** and measures from *its* first
day — bot and both benchmarks alike, so the chart reads "since this account
started". Old rows are kept as legacy history, and the cross-account view is
still available on request if you ever want to see it. Switching accounts from
here on starts a clean line instead of faking a crash.

Two more things while in there: the chart's last point used to be up to an hour
stale (the snapshot job runs hourly) — it now refreshes on load. And **hovering a
day tells you which strategies moved it**, in the same percentage points the
line is drawn in, like the backtest chart's per-symbol breakdown. That
attribution is *realized* P&L, so it won't always add up to the whole day's step
— open positions move the line too, and the card says so.

## Backtests and searches stop re-downloading the same history (2026-07-30)

Every backtest and every parameter search used to pull its bars from Alpaca from
scratch — the same year of the same symbols, again and again. On a mixed-
resolution search that's a lot of 15-minute bars for data that hasn't changed
since the last time you asked.

The bar cache you already have (the one the scanner sweep fills — SQLite by
default, Postgres if you've pointed `QT_BAR_CACHE_URL` at one) now sits in front
of those fetches. It reads what's already stored, downloads only the missing
recent edge, and saves what comes back. Re-running a search after tweaking a
setting is now mostly free.

Three rules keep it honest, and they matter more than the speed:

- **A bar that hasn't finished is never stored.** Today's daily bar and the
  15-minute slot currently ticking still have moving closing prices. The cache
  never updates a row once written, so saving one would mean every future run
  reading a wrong price for that bar — forever. Only definitively closed periods
  are saved. You still *see* the live bar in your results; it just isn't kept.
- **The cache can never break a backtest.** Not configured, database down,
  corrupt, anything at all — it logs and quietly falls back to a normal download.
- **A partial series is never passed off as complete.** If a symbol's cached
  history has a hole in it, or starts later than the window you asked for, that
  symbol's whole window is re-downloaded rather than handed to the backtester
  with a month silently missing. Slower in that one case, never wrong.

Stocks and crypto go to their own tables (they disagree about what "a day"
means), as do daily and 15-minute bars. Scanner replay and the basket sweep were
already cached and are untouched.

## The optimizer stops tuning your stops against a replay that can't see them (2026-07-30)

Yesterday the backtest learned to run mixed resolution — 15-minute bars for the
stops, daily closes for the MACD/RSI signals. The **optimizer** hadn't caught up,
and that mattered more than it sounds.

The search tunes four knobs: minimum gain today, trailing stop, stop-loss and
take-profit. **Three of those four only ever trigger intraday.** But a MACD or RSI
strategy was flatly refused on intraday bars and forced onto daily ones — where a
stop is only checked at the closing price. On daily bars a 2% stop almost never
fires, so tightness looked practically free, and the search happily drifted toward
stops that would have whipsawed you out repeatedly in real trading. It wasn't just
inconsistent with the backtest; it was quietly recommending bad numbers.

**Now the search runs mixed resolution too.** A strategy with daily signals *and*
a price-triggered exit gets the same deal the backtest gives it: entries and exits
replayed on 15-minute bars, MACD and RSI still read off completed daily closes.
Every stop the search tries is now scored on whether it would genuinely have been
hit. The old "use 1 Day" rejection still applies to a MACD/RSI strategy with no
stop at all — there, an intraday replay would buy you nothing and only make the
signals twitchy. The bar-size dropdown says which of the two you're getting, and
warns that a mixed search takes a good deal longer (~26× the bars per day).

One thing you can't see but should know about: the daily signal history is handed
**whole** to both halves of the in-sample / out-of-sample split. Only the
15-minute replay timeline is cut in two. Split the daily series as well and the
out-of-sample half — the only number the optimizer treats as real — would lose its
MACD/RSI history and silently report "no trades". Two tests now fail loudly if
anyone ever does that.

The **basket sweep** still runs on daily bars, and now says so on the page: 12
baskets × 25 symbols of 15-minute bars is an enormous download. Its *ranking* is
still fair (every basket is scored the same way), but treat a row's stop values as
indicative and re-run that basket through the single-strategy search before
trusting them.

## Backtests can now be honest about signals AND stops at the same time (2026-07-30)

Until today a MACD or RSI strategy had to pick which half of its own rules the
backtest would lie about.

The signals had to come from **completed daily closes**, because that is exactly
what the live engine reads — so those strategies were forced onto daily bars. But
a daily replay checks your exit rules **once a day, at the close**. A position
that dipped straight through your stop-loss at lunchtime and clawed its way back
by 4pm was scored as a *winner*. Live, it would have been sold. For crypto it was
worse still: a daily bar covers a full 24 hours of continuous trading, so it hid
even more. The alternative — replaying on 15-minute bars — fixed the stops but
computed MACD/RSI off 15-minute closes, which whipsaw and look nothing like live.
Correct signals with fake stops, or correct stops with the wrong signals.

**Now it does both at once.** A strategy with daily signals *and* a
price-triggered exit (stop-loss, trailing stop or take-profit — and a hard stop
is mandatory, so this is most of them) is replayed on **15-minute bars**, with
MACD and RSI taken from a **separate daily series**. Your stops are checked every
15 minutes, and the signals are still the ones live would have seen.

The part that matters most is the part you can't see: on any 15-minute bar during
a given day, the indicator is derived **only from daily closes that finished
before that day started**. Mid-day, live, today's close hasn't happened yet — so
the backtest is never allowed to know it either. That rule is enforced in one
place and pinned by a test that builds a day whose own close *would* flip MACD
from bearish to bullish, then proves every bar of that day still reads bearish.
Without it, every backtest of every MACD strategy would quietly flatter itself.

Expect these runs to look **worse** than the old daily ones. That's the point:
the losses were always there, the daily replay just couldn't see them. The bar
size shown under the form now says what actually happens ("signals from daily
closes, stops checked every 15 minutes"), and the "your stops weren't simulated"
warning correctly stops appearing on these runs. Portfolio (multi-strategy)
backtests still pick one resolution for now.

## Fixed: "max holding time" could be silently ignored; crypto loses a fake toggle (2026-07-30)

Two related fixes, one of them a genuine bug, both found by putting the question
*"what does 'intraday' even mean for crypto?"* through the advisory council.

**The bug: a max-holding-time limit could silently not fire.** It was evaluated
*after* swing mode's "be patient on the entry day" rule, so setting "max hold 2
hours" on a swing strategy quietly meant "some time tomorrow" instead. A time
limit you set is a hard ceiling — it now sits with the stop-loss and trailing
stop, above the patience rule, and always fires. Affects stocks and crypto.

**Crypto no longer shows a "swing vs intraday" choice**, because it never
actually did anything for crypto. That toggle's whole job is to defer the softer
exits until the day *after* you buy — measured against New York's midnight,
which is meaningless for an asset that trades 24/7. So a crypto strategy set to
"intraday" got no timed sell at all; the label promised something the engine
never delivered. Now crypto strategies show, in that exact spot, the control you
actually wanted: **Max holding time**, with the plain-English note that crypto
has no market close, exit rules are live from the moment you're filled, and
stop-loss/trailing stop always apply. Crypto intraday momentum still works —
it's what the app is best at — it's just honest about how you bound a trade now.

Knock-on: the backtester used to infer crypto's bar size from that toggle, so it
now follows the hold limit instead (a cap of ≤48h means short-horizon trades that
need 15-minute bars to simulate stops honestly; no cap means daily bars are right
and much cheaper). The "Trading style" and "Max holding time" ? bubbles now spell
all of this out, including that a hold limit can only fire while QT is running.

## Dashboard: all open positions, per strategy — plus quicker jumps (2026-07-30)

- **New "Open positions — all strategies" card on the Dashboard.** Every open
  position across every strategy in one table: owner strategy, symbol, mode,
  quantity, entry vs current price, unrealized P&L, and held-since. This is the
  answer to a real confusion: the "position already open for this symbol" rail
  is **account-wide**, so the strategy holding the position is often not the
  one that got blocked — now you can see exactly who holds what. Refreshes
  every 30s; degrades gracefully to entry data if prices are unreachable.
- **Engine heartbeat moved home** — it now lives in the Engine card (where the
  mode switch is), not the Market card.
- **The strategy editor gains "Backtest →" and "Optimize →" buttons** next to
  Save/Cancel, jumping straight to those tabs with the strategy preselected.
  They run the last *saved* version — the tooltips say so in case you have
  unsaved edits open.

## Crypto "day gain" now means the same thing everywhere: rolling 24h (2026-07-30)

A real inconsistency, caught by a user comparing screens: the crypto
**scanner** measured gains over a **rolling 24 hours** (deliberately — crypto
has no daily close, and that's how crypto sites quote change), but the
**strategy engine** for a hand-picked crypto list measured **since 00:00 UTC**
(Alpaca's calendar bar). So SOL/USD could show +0.95% on the scanner while the
strategy saw +0.23% and skipped the buy — the threshold you calibrated against
one number was judged against another. The watchlist and the backtester's
intraday crypto mode had the same midnight-UTC baseline.

Now the scanner's rolling-24h definition is THE crypto day-gain everywhere:
engine candidates (custom lists and ranked universes), the watchlist's "today"
column, and the backtester's intraday crypto replay (which measures each bar
against the bar ~24h back). Daily-bar crypto backtests are unchanged — daily
closes already sit exactly 24h apart. Stocks are untouched; they genuinely have
a session day. The "Min gain today" ? bubble now spells out both definitions.

## Backtest form polish: edit shortcut + right-sized inputs (2026-07-30)

- Each strategy column on the Backtest page gains an **"Edit this strategy"**
  shortcut that jumps straight into the editor on the Strategies tab (which
  opens and scrolls to it automatically).
- **History** and **Spread cost** are now compact fields with their unit
  ("days", "%") shown inside the box — no more card-wide inputs for a
  three-digit number. (The strategy dropdown itself already gets the new
  select styling from the entry below — it's global.)

## Polish: modern dropdowns, right-sized symbol search (2026-07-30)

Every dropdown in the app sheds the dated stock-browser look: flat panel
surface, a chevron matching the app's icon set, hover/focus states like every
other control, and a dark option list on Windows (it used to flash to a light
native palette). Still a native `<select>` underneath — keyboard and screen
reader behaviour are untouched. The symbol-search box is also capped at a sane
width — a six-character ticker doesn't need the whole card — while the
suggestion list below stays wide enough for full company names.

## Onboarding: the app now explains itself from the first screen (2026-07-30)

- **README rewritten to match reality.** The status section had been frozen at
  "Phase 2 in progress" — it now lists what actually exists (backtester with
  three modes + scanner replay, optimizer, basket sweep, baskets, bar cache…),
  drops the long-gone PDT guard from the safety-rails blurb (the SEC retired
  the rule in June 2026; QT's no-leverage cap and trade-rate brake replaced
  it), and gains a **step-by-step first-run guide**: Google OAuth client →
  Alpaca paper keys → universe → preset strategy → backtest → optimize →
  shadow → paper → scoreboard.
- **The same guide lives in the app**, so nobody needs GitHub: the setup wizard
  now previews the road ahead, and the Dashboard shows a **Getting started**
  checklist — with jump buttons to each tab — until your first strategy exists,
  then retires itself.

## UX batch: compact strategies, sticky nav, folded settings, honest backtest universe (2026-07-30)

- **Strategies pack tight.** Each strategy is now a compact folded row (name,
  state, one-line summary); expand the one you care about for holdings, ranking,
  last run and actions. Clicking **Edit** now scrolls you to the editor (it was
  easy to miss at the top), switching to edit a different strategy warns that
  unsaved changes will be lost (previously it silently did nothing — a real
  bug), and every strategy gains an **Optimize** action that jumps straight to
  the Optimizer with it preselected.
- **The top tab ribbon stays visible** while you scroll.
- **Settings cards fold** to their titles with a +/− toggle — everything starts
  collapsed, including (especially) **Danger zone — liquidate holdings**, which
  is now double-folded inside Broker connection.
- **The backtest can no longer deviate from a strategy's universe.** For a
  scanner strategy, scanner replay is simply ON with the strategy's own top-N —
  the checkbox and the "risers per day" knob are gone (change them on the
  strategy, not the test). The Optimizer also lost its 1-hour bar option,
  matching the backtest.

## Zoom into any chart to see the detail (2026-07-29)

Testing a long backtest — say 500 days — meant squinting at a wall of points
where a single interesting week was only a pixel or two wide. Now you can zoom.

- **Drag across a chart to zoom in.** Press and drag a horizontal range on the
  plot; a translucent band shows what you're selecting, and on release the chart
  zooms to just those days, stretched to fill the width so you can read them.
- **Everything zooms together.** On the backtest chart the equity lines, trade
  markers, hover crosshair and date labels all follow the window. On the
  watchlist price chart the price line, moving-average/Bollinger overlays,
  buy/sell markers *and* every sub-panel (volume, MACD, RSI, relative strength)
  share the same zoom, so they never drift out of line with each other.
- **Get back out easily.** A small "Reset zoom" button appears while you're
  zoomed in; click it (or just double-click the chart) to return to the full
  range. A tiny accidental drag is treated as a normal click, so hovering for
  values still works exactly as before.

## Optimizer fix: same MACD/RSI warm-up, and it mattered more here (2026-07-29)

The optimizer splits history into an in-sample slice (it searches on) and an
out-of-sample slice (it validates on — the number you're meant to trust). Both
slices had the same dead zone as the plain backtest, and the out-of-sample one
was hit hardest: it starts partway through the window with **no** earlier bars,
so for a MACD/RSI strategy the signal was undefined for roughly its first 35
bars — which for a typical run is nearly the whole slice. The "honest verdict"
was effectively being measured with the indicator switched off.

Now the optimizer fetches the same ~150 days of warm-up before the window (daily
MACD/RSI/ATR strategies only) and gives **each** slice its own warm-up history:
the in-sample slice trades from the window start, the out-of-sample slice trades
from the split boundary with everything before it — including the whole
in-sample window — feeding the indicators. So both slices judge the strategy
with live signals from their very first traded bar. If you optimized a MACD or
RSI strategy before, re-run it: the out-of-sample numbers were understated.

## Audit: consistency fixes after the no-forced-sale change (2026-07-30)

A consistency pass over the day's features caught three seams left by the
"positions stay open at the end" change:

- **The optimizer had silently gotten harsher.** Its minimum-trades gate counted
  only *closed* trades, so a config that entered positions and held its winners
  to the end scored as if it never traded — and could never win the search. The
  gate (and the out-of-sample "untested" rules in the optimizer and basket
  sweep) now count **entries** (closed trades + positions still open), restoring
  the original intent. Result tables show "OOS entries" accordingly.
- **Buys that never exited had vanished from view.** Chart buy markers, the
  trade log, the compare chart, "Trades in view", and the portfolio log were all
  built from closed trades only — so a backtest's last few entries (still open
  at the end) appeared nowhere except the "Still open" panel. They're back
  everywhere, labelled "still open at test end".
- **Stale bits:** the optimizer still offered 1-hour bars (removed, same
  rationale as the backtest — 15-min is strictly more faithful), and the compare
  head-to-head still claimed "same universe & cash" when each strategy runs its
  own universe and sleeve (reworded).

Plus seven new borderline-edge tests: entry on the window's final bar, spread
cost as the entry-day attribution, same-day round-trip attribution, warm-up days
excluded from attribution, held-to-end counting as tested (optimizer + sweep),
and a SPY-less sweep still ranking rows as untested.

## Backtest chart: hover a day → see what was held and what it cost you (2026-07-30)

When the equity line moves on a day with **no trades**, the cause was always
invisible — a position held overnight did it, but nothing said which one. Now
the backtest records, for every simulated day, **which positions were open and
each one's contribution** to that day's move. Hovering a day on the chart shows
a second line under the trade detail: e.g. *"2 open: NVDA −0.56% · GOLD +0.06%
→ day −0.50%"* — in **percentage points of the account**, the same unit as the
chart's y-axis, so the holdings visibly sum to the line's day-over-day move. A
position closed that day appears too (labelled "sold"), entries count from
their fill price, and the per-day sum always equals the equity curve's move —
an exact decomposition, not an estimate. Biggest mover listed first.

## Basket sweep: "which theme would have beaten SPY?" — answered honestly (2026-07-29)

A new one-click experiment at the bottom of the Optimizer page: **Sweep all
baskets**. It runs the *same* parameter search across **every basket** (one
identical momentum template — $1k/trade, $5k sleeve, max 5 positions, daily
bars — so the only variable is the basket itself), then ranks the winners by
their **out-of-sample margin over SPY**: each basket's best config, measured
only on the slice of history its search never saw, against what SPY did over
that exact same window.

The honesty rules are inherited from the optimizer wholesale: in-sample numbers
are context, not proof; every row shows its combination count; a winner that
made **no out-of-sample trades ranks last as "untested"** no matter how good its
numbers look; and the leader's warnings ride along. One click saves any row as a
**disabled draft strategy** on that basket — to review, shadow, and paper-trade,
never to enable automatically. The point: the leaderboard's numbers come from
the backtester on real data, not from anyone's (or any AI's) opinion.

## Backtest: positions open at the end stay open (no forced sale) (2026-07-29)

A backtest used to **force-sell** every position still held on the last bar and
count that synthetic sale as a completed trade. That polluted the stats — a
position the strategy never chose to exit could show up as a "win" or "loss" it
never actually took, skewing win rate and profit factor. Now those positions
**stay open**: they're marked to market (so their unrealized gain/loss still
counts in net P&L and the equity curve, unchanged), but they're no longer
counted as trades. Win rate, profit factor, avg win/loss and the trade count now
reflect only **real strategy exits**.

A new **"Still open at test end"** panel lists what was held — symbol, entry,
current mark, unrealized P&L, and how long it was held — in the single, compare,
and portfolio views (tagged by strategy where more than one is involved). The
portfolio contribution table gains an **Unrealized** column, and realized +
unrealized per sleeve reconciles to the portfolio's net P&L.

## Backtest results: one metrics table, not stat boxes (2026-07-29)

The row of big stat boxes (Net P&L, Trades, Win rate, …) at the top of a backtest
result is now a compact **Metric | Value** table. In Compare mode those boxes
were pure duplication — the head-to-head table right below already shows the same
numbers for both strategies — so they're gone there, leaving just the
head-to-head. Single and Portfolio results get the same table, so all three views
read consistently. (The capital-deployment section and per-strategy contribution
breakdown are unchanged.)

## Watchlist: add a symbol without picking stock vs crypto first (2026-07-29)

Adding to the watchlist no longer needs the Stock/Crypto dropdown up front. Just
type — the search now spans **both** asset classes at once, and each result shows
a small icon (a candlestick for stocks, a coin for crypto) so you can tell them
apart as you pick. The picked symbol carries its own asset class, so it's added
correctly either way. (The Stocks/Crypto filter over the existing list is
unchanged — this was only about the add box.)

## Zoom a chart → see the trades in that window (2026-07-29)

Building on the drag-to-zoom charts: when you zoom the backtest chart into a
stretch, a **"Trades in view"** panel now appears under it, listing every buy and
sell inside the visible dates. In **Compare** mode it's tagged by strategy — so
when two near-identical strategies diverge (one line dives, the other doesn't),
you can zoom the divergence and read, trade by trade, exactly what each one did
differently. The chart reports its visible window up to the page; the panel
clears when you reset the zoom or run a new backtest.

## Backtest: "Compare" is its own mode, and bar size / cash are automatic (2026-07-29)

Tidied the backtest form so it stops asking for things it can figure out itself:

- **Three modes now: Single strategy · Compare · Portfolio.** "Compare against"
  used to sit on the single-strategy form always; now it only appears when you
  pick the **Compare** tab. Single mode is just one strategy, clean.
- **Bar size is no longer a dropdown — it's derived from the strategy.** MACD/RSI
  → 1 Day; VWAP → 15 Min; a plain strategy follows its trading style (swing → 1
  Day, intraday → 15 Min). **1-hour is gone**: 15-min is a strictly more faithful
  intraday simulation, and the live engine ticks every ~60s, so an hourly bar
  would miss intraday stops and VWAP crosses. In Compare mode both strategies
  share the finer of the two bar sizes (they must, to sit on one chart); if one
  is daily-only and the other intraday-only, that's flagged as untestable
  together.
- **Starting cash is no longer typed — it's the strategy's sleeve.** That's the
  capital it actually gets live; an arbitrary number just made idle cash look
  like a strategy flaw. In Compare mode each strategy runs on its own sleeve.

This mirrors the Portfolio backtest, which already derived its account and bar
size. History (days) and spread cost stay editable.

## Comparison backtest: less duplication, a real two-line read (2026-07-29)

Running a backtest with a "Compare against" strategy used to repeat most of the
single-strategy layout. Tightened it up so the comparison reads as a comparison:

- **Both strategies' trades now show on the chart.** The equity graph already
  drew two lines; now each strategy's buys/sells sit on *its own* line, and
  hovering any day lists who traded and why (name-prefixed) — so you get the
  trade detail without two separate logs.
- **The trade log is hidden in compare mode.** Two full logs side by side was
  noise; the chart's hover covers "who traded when".
- **Capital deployment is per strategy.** "Most ever invested" and "Time in
  market" are now rows in the head-to-head table (alongside return on money
  used), so you can see how each strategy used its cash in one place instead of
  a duplicated section.

## Sizing guardrails: catch the "all-in" trap before it bricks a strategy (2026-07-29)

A subtle, costly config trap: if your **$ per trade** is as large as your whole
sleeve/account, the strategy can hold only one position — and because the
no-leverage rail caps spending at your real equity, a *single* losing trade
drops you below one full position and silently blocks every trade after it. A
backtest of exactly this looked like "the strategy does nothing for months" when
really it went all-in once, took a small loss, and could never afford another
position. Three additions make this impossible to miss:

- **Strategy builder warning** — when $ per trade ≥ the sleeve, a red flag now
  explains the all-in trap in plain English and suggests a fraction (e.g. a fifth
  of the sleeve for ~5 positions).
- **"How many positions fit" helper** — under the sizing fields, a live line
  spells out the real cap: capital (sleeve ÷ per-trade) vs your **Max positions**
  vs how many symbols your universe actually has, and names which one binds. It
  also flags when Max positions is set higher than the real limit (a no-op) or
  lower (parking cash on purpose).
- **Backtest trade log** — a no-entry stretch caused by this now reads **"not
  enough funds for a full position (no-leverage cap)"** instead of a vague
  "blocked by a risk rail". The other rails (sleeve full, cooldown, wash-sale,
  max positions, trade-rate, daily-loss) are likewise named specifically.

## Backtest fix: MACD/RSI now work from day one of the window (2026-07-29)

Fixed a real bug that cost a lot of debugging time: a MACD or RSI strategy
couldn't trade for roughly the **first 35 days** of a backtest window, because
those indicators need a run-up of prior closes to be defined and the backtest
only ever fetched the window itself — so the signal sat "dead" until enough bars
had accumulated *inside* the window. That's why an obviously-bullish day early in
the window would show "MACD not bullish" and skip the trade.

Now, when a strategy uses a daily indicator (MACD, RSI, or ATR) on **1 Day**
bars, the backtest quietly fetches ~150 extra calendar days of history *before*
your window. Those warm-up bars feed the indicators only — they never trade,
never touch the equity curve, and never appear in the trade log — so MACD/RSI/ATR
are live from the very first day of the window you actually asked about. This
mirrors the live engine, which already looks back 120 days for its MACD. Warm-up
is skipped on intraday bars (where windows already hold plenty of bars, and
MACD/RSI backtests are locked to daily anyway).

## UI: consistent Lucide SVG icons (2026-07-29)

Swapped the text-glyph action icons (Enable/Pause/Edit/Delete, the modal close
button, the market-closed note, and the ⚠ warning markers) for a consistent
Lucide SVG icon set, driven from one place so size, stroke and colour stay in
step across the app. Sort arrows, disclosure carets and prose marks stay as
text. Purely a look-and-feel change — nothing about behaviour moved.

## Optimizer now tunes MACD speed + fuller RSI (2026-07-29)

The parameter search can now tune the **MACD speed** — it searches the slow-EMA
period (lower = a faster, less-laggy MACD) and scales the fast line along your
strategy's own ratio, so the whole MACD gets faster/slower while keeping its
shape. This is the knob for the "MACD is too laggy" problem. RSI tuning is also
completed: alongside Max RSI and the overbought exit, it now tunes **Min RSI**
too. As before, each knob is searched **only when your strategy already uses that
signal**, and the results table / plateau grid show the extra columns only then.

## Rotation-strategy tooling: regime exit, MACD ranking column, RSI optimizer (2026-07-29)

A batch that makes the rank-and-rotate workflow more complete:

- **"Sell to cash when the market turns down"** — a new stock exit that flattens
  the strategy's positions when the S&P 500 drops below its 200-day average (the
  exit-side companion to the regime *entry* filter). This is the real "go to cash
  in a downturn" switch: pure rank-and-rotate otherwise just holds the least-bad
  names. Off by default, fail-safe on missing data. Like the entry regime filter,
  it's a **live overlay not modelled in backtests** — for downturn behaviour in a
  backtest, lean on the MACD-bearish / stop exits (which are modelled).
- **MACD column in "Current ranking"** — see each candidate's daily momentum
  direction (Bullish/Bearish) next to its rank metric.
- **Optimizer tunes RSI thresholds** (Max RSI / Sell-if-RSI-above) — but only for
  strategies that already use them, so it refines your factors rather than adding
  new ones.
- **Backtest** hides the scanner-replay option for non-scanner strategies (it
  honours whatever universe the strategy is set to), and the **strategy builder**
  warns when the intraday-only VWAP rule is left on a swing/rotation strategy.

## RSI as a strategy factor — rank, entry band, and overbought exit (2026-07-29)

RSI (the 14-day momentum oscillator, already shown on the watchlist) is now a
**strategy signal**, wired the same way MACD is — so you can build a rank-and-
rotate strategy on RSI + MACD together:

- **Rank a basket by RSI** — a new `rank_by` option; ranked highest-first
  (strongest recent momentum). Because that also means the most *overbought*
  names rank top, it pairs naturally with the overbought exit below.
- **RSI entry band** — "Min RSI / Max RSI" (0 = off) under Advanced entry options.
  Setting Max RSI to ~70 skips names that are already overbought, so you enter
  strength that still has room instead of buying the top.
- **Overbought exit** — "Sell if RSI above" (0 = off) under Advanced exit options:
  book the gain when a holding gets stretched.

All three are computed from **completed daily closes** (a swing-timeframe signal,
like MACD — it doesn't wiggle intraday), and the **backtester** evaluates them
identically, so a strategy that uses RSI backtests faithfully. RSI stays off by
default; existing strategies are unchanged.

## Watchlist: RSI column + a column configurator (2026-07-29)

The watchlist now computes **RSI (14)** per symbol — the 0–100 momentum
oscillator (>70 overbought, <30 oversold) — shown as its own column, with
overbought/oversold values subtly cued and the reading explained in its ? bubble.

The old all-or-nothing "Show extra columns" toggle is replaced by a **Columns**
menu: tick exactly which optional columns you want (30 day, Daily move, vs 200d
avg, RSI, Trend), and your choice is remembered in the browser. Adding more
columns later is now a one-line change.

## Optional market orders + fractional shares, per strategy (2026-07-29)

QT's default is still **marketable limit orders and whole shares** — the
price-protected path. But that meant a small "$ per trade" could never buy an
expensive name: a $200 budget buys 0 whole shares of a $700 stock, so the buy was
skipped and the bot moved on to a lower-priced (often lower-quality) symbol
instead. Each strategy now has a **"Buy & sell at market price (allow fractional
shares)"** toggle (Sizing & risk section, off by default). Turn it on and that
strategy sends plain **market orders sized by dollar amount** — so $200 buys a
fractional slice (~0.28 shares of a $700 name) and fills immediately. The
trade-off, spelled out in the ? bubble: a market order takes whatever price is
available, with no limit to protect you on a fast or thin move. Backtests of a
market+fractional strategy now size fractionally too, so an expensive-name
strategy no longer shows a misleading 0 trades.

As a side benefit this also makes **crypto** fills immediate, which removes a
class of "orphan" positions: a slow-filling limit order that QT gave up on (and
canceled) could still fill at Alpaca a moment later, leaving a real position with
no open trade in QT's journal — invisible in the per-strategy holdings view. QT
now re-checks a canceled order and **adopts a late fill** instead of orphaning it,
on the default limit path too.

## Starter baskets replaced with 12 sector/theme lists (2026-07-28)

The shipped starter baskets have been swapped out for a broader, more useful set:
**11 GICS-style sector baskets** — Information Technology, Health Care, Financials,
Consumer Discretionary, Consumer Staples, Industrials, Communication Services,
Energy, Utilities, Real Estate, Materials — each with roughly 30 large-cap US
stocks, plus a **High-Yield & Dividend** theme (30 income-oriented names). The old
starter set (Defense, Banking, Gold & Mining, REITs, Big Tech, Semiconductors,
Energy, Healthcare, Sector-ETFs) is gone from what ships to new installs.

Seeding now keeps these baskets in sync: on start-up the shipped baskets are
refreshed to match the canonical lists, so an update reaches you automatically.
Baskets *you* created are never touched. Note: on an already-running instance the
old starter baskets aren't deleted for you — you can remove any you don't want from
the Baskets screen. A handful of energy/materials names in the sector lists have
since been acquired or merged away (Pioneer/PXD, Marathon Oil/MRO, WestRock/WRK) —
they're included as given but may not trade on Alpaca, so prune them if you like.

## Optimizer explains a 0-trade result instead of looking like a failure (2026-07-28)

If an optimizer run comes back with 0 trades on every combination (0% in- and
out-of-sample), that's almost never "the strategy is unworkable" — it's usually a
setup mismatch (e.g. the **"price above VWAP"** rule or an **entry time window**
on **daily** bars, which can't be evaluated intraday, so every entry is rejected).
The backtest already computes a plain-English reason for this; the optimizer was
throwing it away. Now:

- The optimizer **surfaces that reason** (from the most permissive combo) at the
  top of the results — "No configuration traded — this isn't a verdict on the
  strategy, it's a setup issue: …" — so a 0-trade run is self-explanatory.
- The Optimizer now **auto-picks 15-minute bars** when the selected strategy uses
  VWAP or an entry-time window (intraday rules that daily bars can't evaluate), so
  the common case just works — with a note explaining why, and the daily default
  everywhere else. If you override back to 1 day with those rules still on, the
  backend **fails fast** with clear guidance rather than running an empty search.

## Optimizer & backtest symbol cap raised 25 → 50 (2026-07-28)

A 30-symbol sector basket wouldn't optimize ("Max 25 symbols per search"). The
optimizer downloads bars **once, batched**, then reuses them across every
iteration, so the symbol count barely touches the rate limit — the 25 was just a
conservative copy from the backtest. Raised both to **50**, which comfortably
fits a full sector basket. (Subsetting to a top-25 by rank was considered and
rejected: validating a parameter set across the *whole* basket is the point —
params that survive 30 names are far likelier real than ones tuned to a picked
25.)

## Journal + P&L are now per broker account (2026-07-28)

After switching Alpaca paper accounts, the journal and per-strategy P&L still
showed the OLD account's trades. Now every trade is **stamped with the account it
was made on** (the Alpaca account number, captured on key-save and on each engine
cycle), and the **Journal** and Dashboard **"Strategy contributions"** views
default to the **current account** — with an **Account** dropdown to view a past
account, the legacy pre-tagging trades ("Earlier / untagged"), or "All accounts".
So the moment you point QT at a different account, the views go clean on their
own; nothing is deleted.

New: `GET /api/engine/accounts` (the accounts present in history) and an optional
`account` filter on `/journal`, `/strategy-pnl`, and `/strategy-pnl-daily`. The
account picker only appears when there's more than one account to choose from.

Note: trades made *before* this change are untagged; a one-time SQL backfill can
assign them your old account id if you want them attributed rather than grouped
as "Earlier".

## Strategies: "Current ranking" — see who's eligible in a ranked strategy (2026-07-28)

For a ranked strategy (a basket, or a watchlist/custom list with "Rank & take top
N" on), the card now has a **"Current ranking — who's eligible right now"**
expander. It ranks the *whole* pool live by the strategy's metric and shows every
symbol with its rank and value, marking the top-N (✓) that the strategy will
actually consider and greying out the rest. So if a name you expected (e.g. AAPL)
isn't being bought, you can see at a glance that it's ranked, say, #12 — well
outside the top 3 — and never reaches the entry rules. Backed by a new
`GET /api/strategies/{id}/ranking`; non-ranked strategies get a short note
explaining why there's nothing to rank. The live ranking uses the exact same code
path the engine uses to pick candidates, so what you see is what it does.

## Strategies: "Last run" — see exactly why a strategy did (or didn't) buy (2026-07-28)

Every strategy card gains an expandable **"Last run — why it did / didn't buy"**
section: the engine now records a decision trace each entry cycle, and this shows
the most recent one. It tells you:

- **When** it last ran and **where it looks** for candidates — including the
  crucial "top N of the basket, ranked by X — only these are evaluated" line, so
  it's obvious when a name you expected (e.g. AAPL) wasn't even considered because
  it's not in the top-N.
- A one-line **outcome** (e.g. "Regime filter blocked stock entries", "Market
  closed", "Evaluated 3 candidate(s); bought 0").
- A per-symbol table: each candidate it evaluated, its day move, the **decision**
  (bought / skipped / blocked) and the **why** in plain English — "MACD not
  bullish", "price not above VWAP", "day gain 0.30% < required 0.50%", "wanted to
  buy but max positions reached", etc.

Backed by a new `GET /api/strategies/{id}/last-run`. The trace is in-memory (it
resets when the app restarts) and building it never affects trading — the entry
loop is wrapped so a trace hiccup can't change a decision.

## Strategies: see the holdings each strategy currently owns (2026-07-28)

Every strategy card now has an expandable **Holdings (N)** section (shown when it
has open positions) listing exactly what that strategy is holding right now:
symbol, quantity, entry price, current price, and **unrealized P&L** (with a live
total). Prices are best-effort from Alpaca and degrade gracefully to entry data
if the broker is momentarily unreachable. Backed by a new
`GET /api/strategies/{id}/holdings`.

## Liquidate: closing orphans is now opt-in (2026-07-28)

The "Liquidate holdings" action now defaults to closing **only the positions QT
tracks** — matched to the broker by the same normalization reconciliation uses,
and by QT's *own* quantity, so a co-existing bot's shares in the same symbol are
never touched. A separate checkbox, **"Also close positions QT doesn't track
(orphans)"** (off by default, with a clear warning), does the whole-account
flatten. Orphans should never exist, and if another bot trades the same Alpaca
account, QT must not close its positions.

## Settings → Broker connection: switch accounts & liquidate everything (2026-07-28)

You can now manage the Alpaca connection AFTER first-run, from **Settings →
Broker connection** — previously the keys could only be entered once in the setup
wizard. Two things live here:

- **Change / replace API keys** — paste a different Alpaca paper (or live) key
  pair to point QT at another account. QT verifies them against Alpaca before
  saving (same validation as first-run). Use it to move to a fresh paper account.
- **Liquidate all holdings** (danger zone) — closes **every** position at the
  broker at market, *including any QT doesn't track* (the "orphan" holdings the
  reconciliation warnings flag), cancels resting orders, and marks QT's own open
  trades closed. It's the clean-slate button for starting over. Gated behind
  typing **LIQUIDATE** to confirm; it fires a Slack alert and an audit entry, and
  reports how many positions closed and how many were orphans.

The intended "start fresh" flow: pause the engine → liquidate → replace the API
keys with the new account. (Cashing out at Alpaca itself is done in Alpaca, not
here.)

## Symbol chart overlays: clearer colors, ? explainers, and "good zone" shading (2026-07-28)

Polish on the symbol-detail review chart, from testing feedback:

- **MA50 vs MA200 are now easy to tell apart** — the 200-day line is cyan against
  the 50-day's gold, instead of two near-identical oranges.
- **Every overlay checkbox has a ? explainer** — what it measures and, crucially,
  how to read it: moving averages (trend + golden/death cross), EMA 9/21 (faster
  momentum), Bollinger Bands (volatility envelope), the ATR-stop line, volume,
  MACD, RSI, relative-strength, and the buy/sell journal markers.
- **The "good" zone is shaded green** so it reads at a glance:
  - **RSI** shades the **50–70 band** — healthy uptrend momentum that isn't yet
    overbought (below 30 is oversold, above 70 is overbought/caution).
  - **Relative strength vs SPY** shades **above 1.0** — the region where the
    symbol is out-performing the S&P 500 since the start of the window. Above 1.0
    and rising = a market leader.

## Top-N ranking now works for watchlists and custom lists, not just baskets (2026-07-28)

Ranking a pool of symbols and trading only the strongest few — plus rotating out
of names as they weaken — used to be a basket-only feature. It now works for a
**watchlist** or a **custom list** too, which is the natural home for the
"long-term rotation across a specified list" strategy.

- On a watchlist or specific-symbols strategy, a new **"Rank & trade only the top
  N of this list"** toggle appears (off by default, so existing strategies are
  unchanged). Turn it on and you get the same **Rank by** (momentum / 30-day
  return / relative strength / RS-vs-SPY) + **Take top N** controls baskets have.
- **Rotate out when it leaves the top N** is no longer basket-only — any ranked
  strategy (basket, or a ranked watchlist/custom list) can rotate as strengths
  shift: hold the strongest few, sell one when it drops out, let a new leader in.
- Nothing changes for existing strategies: baskets stay always-ranked; scanner
  and "scanner + watchlist" are already ranked by the scanner, so the toggle
  doesn't apply there. It remains a **live** feature (a backtest can't
  reconstruct the historical daily ranking, so it tests the whole pool).

## Strategy builder shows the symbols in play — editable inline (2026-07-28)

Pick a universe and the builder now shows **exactly which symbols the strategy
will consider**, right there, editable on the spot:

- **Basket** → the basket's members as chips you can remove, plus a search box to
  add more. A clear ⚠ note says editing changes that **shared basket everywhere**
  it's used (and that the strategy still trades only the top-ranked few).
- **Specific symbols** → your own list (as before), now labelled "…in play (N)".
- **Watchlist / Scanner + watchlist** → your watchlist for this asset class, add
  and remove inline (it updates the Watchlist everywhere).
- **Scanner** → explained plainly: it's dynamic (each day's top risers), so there's
  no fixed list to edit — add names to your Watchlist and use "Scanner + watchlist"
  to always include them.

Also clarified the **entry-window** help: the window restricts *buying* only, and
only within regular US market hours — selling (exits, trailing stops, stop-losses)
is never blocked by it, and for stocks nothing trades pre-/after-hours anyway.

## Strategy builder redesigned — grouped sections, compact fields (2026-07-28)

The strategy builder had grown into one long scroll where every new option was
bolted on at the bottom, each explanation sat as a wall of text, and a single
"3%" value got a text box as wide as the screen. It's been rebuilt around how you
actually think about a strategy:

- **Five clear sections**, each an outlined card with a one-line subtitle:
  **Start here** (preset, name, asset class, trading style) → **Universe** →
  **Entry criteria** → **Exit criteria** → **Sizing & risk**.
- **Common controls first, rarer knobs tucked away.** Each of Entry, Exit and
  Sizing has an **Advanced** drop-down: advanced entry (max gain, price band,
  entry window, entry slippage, MACD periods), advanced exit (max holding, exit
  slippage, VWAP/MACD/rotation exits), and advanced sizing (the ATR volatility
  stops & sizing plus the regime override).
- **Value-sized inputs.** A percentage now gets a small box, and related numbers
  sit side by side as a set instead of a stack of full-width slabs.
- **Asset class and trading style are sliders**, not dropdowns.
- The explanatory text is all still there — now in the **?** bubbles next to each
  field, so the form stays scannable and a newcomer isn't hit with a wall of
  prose before they've started.

## Symbol chart: toggleable review overlays (MACD, RS, markers, and more) (2026-07-28)

Click any symbol (watchlist, scanner, backtest) and the detail chart now has a
row of **overlay checkboxes** — each adds or removes its data on the chart, so
you can review what a symbol (and your trades on it) were doing:

- **Buy / sell markers** (on by default) — every entry and exit from the trade
  journal for that symbol, placed on its day, with the price, reason, and P&L in
  the tooltip.
- **50 & 200-day moving averages** and **EMA 9 & 21** drawn on the price line.
- **Bollinger Bands** (20-day, 2σ) as a shaded volatility envelope.
- **ATR-stop level** — an illustrative "close − 2×ATR" line showing how far a
  volatility-based stop sits below price and how it breathes (not a live stop).
- **Volume**, **MACD** (12/26/9 with signal + histogram), and **RSI** (14) as
  their own sub-panels beneath the price, sharing the crosshair.
- **Relative strength vs SPY** (stocks) — the symbol's performance divided by
  SPY's, rebased to 1.0 at the window start; above 1.0 and rising = leading the
  market.

All of it is **display-only** — indicators are computed in the browser from the
daily bars the chart already loads (high/low/volume now ride along in the history
response) and never touch a trading decision. Everything is off by default except
the trade markers, so the chart stays clean until you ask for more.

## Optimizer can now search against the scanner's historical risers (2026-07-28)

The parameter search used to fall back to your watchlist whenever the strategy's
universe was the **scanner** — you couldn't tune a "today's risers" strategy
against the thing it actually trades. Now it can **replay the scanner**, exactly
like the backtest already does: for each past day, only that day's **top-N
risers** (read offline from the bar cache) are eligible to enter, and the search
optimizes the entry/exit knobs against that real, day-varying universe.

- Turn it on with a **"Scanner replay"** checkbox on the Optimizer (it's on by
  default when the selected strategy's universe is the scanner). A **risers per
  day (top N)** control sets how many of each day's movers are eligible.
- The symbol picker, the 25-symbol cap, and the bar-size selector don't apply in
  this mode — the universe is however many names made a top-N list, and the bar
  size comes from the cache (15-minute if you've run an intraday sweep, else
  daily). Needs a completed sweep first (Settings → Historical bar cache).
- The out-of-sample discipline is unchanged: the same top-N eligibility map is
  applied to both the in-sample (first ~70%) and out-of-sample (last ~30%)
  slices, so a symbol can still only be entered on the days it actually rose, and
  only the out-of-sample number is treated as real.

Under the hood the cache-reading logic is now shared by the backtest and the
optimizer (one `load_scanner_replay_dataset` helper), so both build the universe
identically. Fixed-list and basket searches are unchanged.

## Watchlist "Trend" sparkline now shows the 30-day daily trend (2026-07-28)

The little trend line next to each watchlist symbol used to be built from
15-minute **intraday** bars. On the free IEX data feed those bars are thin —
empty outside market hours and sparse for many stocks — so most rows just said
"no data", and the few that had a line often looked flat. Crypto (which trades
24/7) was fine; stocks were the problem.

It now draws the **last ~30 daily closes** instead — daily bars exist for every
tradable symbol and don't depend on the intraday feed, so every row gets a real
trend line regardless of the time of day. The column is relabelled **"Trend
(30d)"**. Green means the period ended higher than it started, red lower.

## Fix: MACD and rotation settings were silently dropped on save (2026-07-27)

The MACD entry/exit toggles (and their periods) and the sector-rotation
"rotate out of the top-N" exit weren't actually being saved — the strategy's
validation model didn't know about those fields, so it discarded them every time
you saved a strategy. In practice that meant turning MACD on, or building a
rotation strategy, did nothing: the flags never reached the engine. Now those
fields are declared (with a guard that MACD's fast period stays below its slow
period), so they persist and take effect. Two regression tests lock it in.

## ATR-based stops & position sizing — optional, off by default (2026-07-27)

A strategy can now size its **stop** and its **position** to each symbol's real
volatility, measured by **ATR** (Average True Range — the symbol's typical daily
move, gaps included). Two independent switches, both **off by default**, that
sit in a new "Volatility-based stops & sizing" area under Sizing & safety:

- **ATR stop** (`atr.stop_mult`, 0 = off). Instead of a fixed stop-loss %, the
  hard stop is placed at **stop_mult × ATR%** below entry. A volatile stock gets
  a **wider** stop and a calm one a **tighter** stop, so ordinary daily wiggle
  doesn't shake you out of a good trade. It stays the **hard** stop (top
  priority), and it's **recomputed from the current bar's ATR every tick**, so
  the stop *breathes* with the symbol's volatility — widening as things get wild,
  tightening as they calm. If the ATR can't be computed (a data blip or too
  little history) it **falls back to the fixed stop-loss** — a position is never
  left without a stop.
- **ATR sizing** (`atr.risk_usd`, 0 = off; needs the ATR stop on). Each position
  is sized so that a stop-out loses **about `risk_usd`**, whatever the symbol's
  volatility: `size = risk_usd / (stop_mult × ATR% / 100)`. A wild name gets a
  **smaller** position, a calm one a **larger** position, for the **same dollar
  risk**. The computed size is **capped at the strategy's sleeve budget** (so a
  very calm name can't compute a size that blows the sleeve) and falls back to
  the fixed **$ per trade** when ATR sizing is off or the ATR is unavailable.

Both features reuse the same look-ahead-safe **daily-bar** ATR (completed bars
only — never today's in-progress bar), fetched together with the MACD signal in
one call so there's no duplicate work. The backtester mirrors both exactly, and
non-ATR runs stay byte-for-byte identical. The editor spells all of this out in
plain English next to each field, with an advanced **ATR period** (default 14).

## Basket ranking: "Relative strength vs S&P 500" + a MACD when-to-use hint (2026-07-27)

Two small additions to how basket strategies rank their members and how MACD is
explained.

- **New basket ranking — "Relative strength vs S&P 500" (`rs_vs_spy`).** For a
  basket universe you can now rank members by how far each one has **out-performed
  the market** over a ~90-day window: the member's return *minus* SPY's return
  over the same span. This is the classic sector-rotation "relative strength", and
  it's different from the existing **"Relative strength (vs 200-day average)"** —
  a stock can sit above its *own* long-term trend yet still be **lagging the
  market**. Positive means it's beating SPY; negative means it's trailing. Like
  every top-N ranking it's a **live** feature only: a backtest can't reconstruct
  the historical daily basket ordering. It's **stock-only** (SPY is a stock
  benchmark), so a crypto basket can't select it — the option is hidden for crypto
  strategies and rejected by the server if forced.
- **MACD "when to turn it on" hint.** Next to the MACD entry/exit switches there's
  now a one-line pointer: best for swing / daily strategies (it avoids buying into
  fading momentum), and better left off for fast intraday trades.

## Optimizer: it now tells you exactly which symbols it tests (2026-07-27)

The parameter search wasn't clear about *which* symbols it validates on, so it
was easy to run one and not know what universe was used. It now spells it out.
Under the symbol picker, a live line says "This search will test on: …" for the
strategy you picked — your hand-picked symbols, the strategy's own list, a named
basket's members, or (highlighted) your watchlist. That last case is the
gotcha: a **scanner** strategy can't be replayed on the historical daily risers,
so the search falls back to your asset-class **watchlist** — now stated plainly
instead of buried. The results header also lists the exact symbols it tested.

## MACD momentum signal — optional entry filter & exit (2026-07-27)

A strategy can now use **MACD** (Moving Average Convergence Divergence, the
classic 12/26/9 momentum gauge) as **two independent, opt-in switches** — both
**off by default**:

- **"Require bullish MACD to enter"** — only open a position while the MACD line
  is above its signal line. It's **fail-closed**: if MACD is bearish *or* there
  isn't enough history to decide, the entry is blocked. An unproven signal is
  never a green light.
- **"Exit when MACD turns bearish"** — sell when the line crosses back below its
  signal. It sits with the *soft* exits: a confirmed bearish cross triggers it,
  an unknown reading never forces a sale, and (in swing mode) it waits until the
  day after entry — while your **hard stop-loss always keeps priority**.
- **Configurable periods** under an advanced disclosure (fast / slow / signal,
  default 12 / 26 / 9), shared by both switches.

It's a **deliberate, explainable toggle you set — not something the optimizer
auto-tunes.** MACD is deliberately kept out of the parameter search.

**A nuance worth stating plainly:** the **live engine always computes MACD from
DAILY bars** (excluding today's still-forming bar, so there's no look-ahead),
whereas a **backtest computes it from whatever timeframe the backtest itself is
replaying** (up to and including the prior completed bar). For the intended
daily/swing use (1Day, or 1Hour tracking a daily signal closely enough) these
line up; on much finer bars they would drift — which is why MACD is documented
as a daily/swing signal.

## Strategy optimizer — a parameter search (2026-07-27)

Instead of guessing a strategy's numbers (min gain, trailing stop, stop-loss,
take-profit), the new **Optimizer** tab **searches** for settings that actually
held up — running the *same* backtester across many combinations. It's a
**parameter search, not "AI"**, and it's built from the ground up to fight
**overfitting** (the trap where settings look brilliant on the history you tested
and fall apart on anything new):

- **Out-of-sample, always.** The search only ever sees the **first ~70%** of the
  history. Every winner is then re-run on the **final ~30% it never looked at** —
  and the app treats *only* that out-of-sample number as real. The in-sample
  number is shown beside it, clearly labelled "not proof".
- **It counts the coins.** It always tells you **how many combinations were
  tested** — a winner out of 12 tries means far less than a winner out of 2,000.
- **Plateaus, not peaks.** Around the winner it sweeps each knob one step either
  way and charts those neighbouring scores, so a dependable setting (its
  neighbours score similarly) is easy to tell from a lone lucky spike.
- **vs buy-and-hold.** It puts the winner's out-of-sample return next to simply
  holding the same symbols — if trading can't beat that, it destroyed value.
- **Validate across several symbols**, never one ticker.

The result is a **hypothesis**, not a verdict: a one-click **"Save as draft
strategy"** creates a new strategy from the winning settings — born **disabled**,
mirroring the one you tuned — that still has to earn its way up shadow → paper.
Nothing is ever enabled for you. The search runs as a background job with a live
progress bar, and reuses the existing backtester unchanged.

## Portfolio (multi-strategy) backtest (2026-07-27)

The backtester could only replay **one** strategy at a time — but live, the engine
runs **all** your enabled strategies at once, competing for the **same account**.
The new **Portfolio** mode on the Backtest page closes that gap: pick two or more
strategies and replay them together over one shared cash balance and the exact
**global risk rails** the live engine enforces — the cap on total open positions,
exposure never exceeding your equity (no borrowing), the account-wide trade-rate
limit, and the daily-loss kill switch. Each strategy still keeps its own sleeve
budget, position sizing, and universe; they simply take turns drawing from one
wallet, just like they would with real money.

You get one **portfolio equity curve** and the usual honest metrics (net P&L, win
rate, max drawdown, trades, profit factor) plus the capital-deployment tiles for
the whole book — and, crucially, a **per-strategy contribution breakdown**: how
much realized profit or loss each strategy added, its trade count, and its share
of the result. Those contributions add up exactly to the portfolio total, so you
can see which strategy actually carried the book and which just diluted it. Same
honesty framing as the single backtest — modeled fills, a partial data feed, and
**past results predict nothing**; a scanner strategy falls back to its watchlist
because a shared timeline can't reconstruct the historical daily risers. The
existing single-strategy backtest and the head-to-head "Compare against" feature
are untouched.

## DCA baseline sleeve strategy (2026-07-27)

A new **"DCA baseline sleeve (weekly)"** preset: an always-on
dollar-cost-averaging sleeve that buys a **fixed set of ETFs on a fixed cadence**
(every 7 days by default) no matter what the market is doing. It's the dumb,
steady baseline the momentum strategies have to beat — the same dollars, rain or
shine, with no timing decisions. Pick the preset (it seeds SPY + QQQ; edit to
your own always-buy list), set "Buy every N days," and it accumulates.

Under the hood each scheduled buy is its **own independent lot** — a clean,
single position — not an averaged-together basis. That keeps the engine's
one-position-per-symbol model intact while letting several lots of the same
symbol coexist: the DCA path bypasses **only** the "already open for this symbol"
check, so a fresh weekly buy is allowed even while earlier lots are still held.
**Every other safety rail still applies** — the sleeve budget, the exposure cap
(never more than your cash), the account-wide trade-rate limit, and the
daily-loss kill switch. Lots are buy-and-hold with no momentum exits unless you
add a stop yourself.

## Sector-ETF relative-strength rotation strategy (2026-07-27)

A new **"Sector rotation"** preset (and the engine support behind it): hold only
the strongest few names in a basket and rotate. It buys the top-N ranked by
relative strength (price vs its 200-day average) and — the new part — **sells a
holding the instant it drops out of the top-N**, rotating into whatever's leading
now. That rank-drop-out exit is a new per-strategy option ("Rotate out when it
leaves the top N"), shown for basket strategies, with a wide stop-loss as the
safety net. Low turnover, and it leans on daily bars so the thin free intraday
feed doesn't matter. Like all top-N ranking, it's a live-engine feature (a
backtest can't reconstruct the historical daily ranking). Pick the preset, then
choose your Sector-ETFs basket in the editor.

## Backtest: compare two strategies side by side (2026-07-27)

The backtest page can now run **two** strategies over the exact same universe,
period, cash and spread and put them head to head — a "Compare against
(optional)" picker next to the strategy selector. When set, both strategies run
and you get a **head-to-head table** (net P&L, win rate, max drawdown, trades,
profit factor, return on money used — the winner of each highlighted) plus **both
equity curves overlaid** on one chart. Because every setting except the strategy
rules is identical, the difference you see is purely the strategy. Part of Phase
4's "side-by-side compare of strategy configs."

## Fix: crypto scanner's volume floor was set ~40× too high (2026-07-27)

Crypto scanner replay was only finding ~16 "riser" days across a whole year of
cached data, and the live crypto scanner was surfacing far fewer movers than it
should. The cause: the crypto scanner's minimum dollar-volume filter defaulted to
**$1,000,000/day**, but Alpaca's crypto feed is thin — even the busiest pairs
trade only ~$70k–$400k a day. So the floor rejected almost every day/pair
regardless of how much they moved. Lowered the crypto default to **$25,000**,
which matches the feed while still excluding essentially-untraded pairs. This
fixes both scanner *replay* (backtests now see a full year of crypto movers
instead of 16 days) and the *live* crypto scanner. Stocks are unchanged. If
you'd set a custom crypto volume filter in Settings, check it's not still up at
the old level.

## App logs now actually appear in the container logs (2026-07-27)

The app never configured logging, so the container only showed uvicorn's access
lines (`GET/POST … 200`) — every one of QT's own log messages (sweep progress,
reconciliation, persistence warnings, and crucially *errors*) was silently
dropped. QT now sends its `qt.*` logs to stdout at INFO by default (override with
the `QT_LOG_LEVEL` env var), so you can actually see what it's doing and diagnose
issues from the logs. Also added a diagnostic line to the crypto daily sweep that
reports how many bars Alpaca returned and over what date range — to track down
why crypto history was only caching ~16 days.

## Persistence is now enforced: no trading on an ephemeral journal (2026-07-27)

The app already *detected* a non-persistent `/data` and warned loudly (red
banner + Slack + log), but it kept trading anyway — and that's dangerous. When
the trade journal doesn't survive a restart, the engine forgets what it holds,
the "don't buy the same symbol twice" rail goes blind (it only checks the local
journal), and the bot **re-buys positions the broker already holds** — duplicate
orders and untracked "orphan" positions. That is exactly how a pile of 2am
crypto buys appeared on one paper account.

Now, when the engine is *confident* `/data` is ephemeral, it **freezes new
entries** — it opens no new positions until the volume mapping is fixed. Exits
and broker reconciliation still run (closing a position is always safe), so
nothing gets stranded. If persistence can't be determined (e.g. local
development, no container), trading proceeds normally — the freeze only triggers
on a confident "this is throwaway storage" verdict, so there are no false
alarms. The fix on your side is still to correct the `/data` volume mapping
(host path → container `/data`, never inverted — see docs/data-persistence.md).

## Fixed the sideways-scrolling page (2026-07-27)

The whole app had a faint horizontal scrollbar: the page was a bit wider than
the window, so you could nudge it sideways. The cause was the row of page
buttons at the top (Dashboard, Scanner, … Settings) refusing to wrap — on a
narrower window they ran off the right edge and dragged the whole page with
them. They now wrap onto a second line instead. As a bonus, wide data tables
(scanner results, trade logs, etc.) now scroll inside their own box on small
screens rather than pushing the page sideways. Nothing looks different on a
normal-width window.

## Choose which Slack messages QT sends (2026-07-27)

Slack was all-or-nothing: set a webhook and you got everything. The Slack
settings card now has a **"What to send"** list where you opt each message type
in or out, saved instantly. The categories:

- **Trade confirmations** — every buy/sell as it happens (on by default)
- **Daily summary** — end-of-day trades + realized P&L (on)
- **Weekly summary** — a Sunday recap of the week's trades, P&L and win rate (off — new)
- **Per-strategy P&L breakdown** — adds a per-strategy split to the daily/weekly summaries (off — new)
- **Reconciliation alerts** — broker-sync mismatches, e.g. an untracked position (on)
- **Engine health warnings** — watchdog alert if the engine stalls (on)
- **Risk & leverage changes** — when leverage is toggled (on)
- **Critical system alerts** — data-persistence / secret-decryption problems (on)

Every existing message is now gated by its category, and two brand-new opt-in
reports were added: a **weekly summary** (Sunday 17:00 ET) and a **per-strategy
breakdown** that enriches the daily and weekly recaps so you can see which
strategy drove the result. The manual "Send test" button always sends,
regardless of these toggles.

## Slack trade alerts: ticker now unmistakable (2026-07-27)

A buy alert like "bought 27 DAMD @ $1.85 — up 17.19% today, above VWAP…" could
be misread — with nothing separating the symbol from the reason, one reader
thought the bot had "bought VWAP". The buy and sell messages now put a `×`
between the quantity and the symbol, bold the symbol itself, and fence the
sections apart with `·` separators and plain labels, e.g. "bought 27 × *DAMD*
@ $1.8500 · reason: up 17.19% today, above VWAP; all rails passed · strategy:
Small cap daily pumps". Same information, just impossible to confuse the ticker
for part of the reason.

## Settings: bar-cache panel reorganised as stocks | crypto columns (2026-07-27)

The historical-bar-cache controls had grown into a hard-to-scan pile — stock
and crypto stats interleaved, buttons and the info toggle scattered, and three
long explanatory paragraphs on top. Reworked into two side-by-side columns,
**Stocks** and **Crypto**, each showing the same four figures (symbols/pairs
cached, days of movers, intraday bars, data through) aligned row-for-row with
its own action buttons beneath. A live status pill (idle / sweeping) sits in the
header, an in-progress sweep shows one shared progress strip, and the step-by-
step explanation now lives in a collapsible "How the sweep works" section so it
stays available without dominating the panel. Same actions and behaviour — just
grouped so the two caches read at a glance.

## Fix: regime filter was silently blocking ALL stock entries (2026-07-27)

The regime filter (which only lets stock strategies open positions while SPY is
above its 200-day moving average) needs ~200 days of SPY daily bars to do its
sum. It was asking Alpaca for those bars without a start date — and Alpaca's
bars endpoint, given no start, returns only the current day's single bar. With
one bar it can't compute the average, so the rail failed closed and blocked
every stock strategy, showing "CAUTION — regime unknown" on the dashboard no
matter what SPY was actually doing. (Crypto strategies were unaffected — regime
gating is stocks-only.) The fetch now asks for a 400-day window, so the average
computes and stock trading is gated on the real bull/bear signal again. Exits
were never affected.

## Crypto cache upkeep now runs every calendar day (2026-07-27)

The nightly job that keeps the scanner-replay cache current used to run only on
US trading days (after the 16:00 ET close) and maintained both the stock and
crypto caches together. That's right for stocks, but crypto trades 24/7 — so on
weekends and US holidays the crypto cache's newest movers lagged by a few days.

Crypto now has its own upkeep job that runs **every calendar day** at 00:20 UTC,
independent of the US market calendar, so weekend and holiday movers stay fresh.
Stocks keep their trading-day-gated 18:00 ET job unchanged.

Along the way, a subtle correctness fix: because a crypto daily bar for "today"
is always still forming (crypto never closes) and the cache only ever *adds*
bars it hasn't seen, a daily run could have cached that partial near-the-open bar
and frozen it — quietly flattening the day's percent change. The daily sweep now
skips the in-progress UTC day and only caches completed days. Both the automatic
upkeep and the manual "Run crypto sweep" button benefit. Still a no-op unless
you've actually built a crypto cache.

## Dashboard: per-strategy contribution breakdown (2026-07-27)

The dashboard scoreboard shows ONE bot line, which can't tell you *which*
strategy made or lost the money. A new "Strategy contributions" card breaks that
single number apart.

It has two parts. First, a table: each strategy's realized (locked-in) profit or
loss, its trade count, win rate, and how many positions it still has open — and
the rows sum exactly to the account's realized total, so nothing is hidden or
double-counted. Each strategy gets a stable colour used everywhere on the card.

Second, a stacked-bar chart of the last 30 days that had trades: one bar per day,
each bar split by strategy, gains rising above the zero line and losses dropping
below. It answers "who contributed what, and when" at a glance — you can see a
single strategy quietly bleeding on days the total still looked fine.

Both are computed straight from the closed-trade journal (grouped by strategy,
bucketed by exit date), so there's no new data to store and the numbers always
match the journal. Only the current engine mode's trades count (paper trades
don't mix into a live breakdown).

The daily chart has a **7D / 30D / 90D / All** window selector above it (added
2026-07-27) so you can zoom the lookback instead of it being fixed at 30 days.
The totals table stays all-time regardless, so it won't always sum to the
windowed chart.

## Crypto scanner-replay backtesting (2026-07-27)

A crypto "today's risers" strategy can now be backtested with scanner replay,
just like stocks — previously the historical bar cache and scanner replay were
stocks-only, so a crypto risers strategy worked live but couldn't be replayed.

The crypto cache lives in its OWN separate tables next to the stock cache, so
adding it never touches (or risks re-downloading) the large stock cache. The
crypto universe is tiny — the ~20–40 tradable USD pairs — so Settings gets one
"Run crypto sweep" button that pulls every pair's daily bars AND ranks each
day's risers in a single step, plus "Sweep crypto intraday" for 15-minute bars.
The crypto cache stats show up on the same panel once you've swept something.

The important subtlety: crypto trades 24/7 and its bars are aligned to the UTC
calendar day, not the US market session. So the crypto replay buckets every day
— movers, eligibility, and the equity curve — by the UTC day, while stocks stay
on the ET session day exactly as before. The nightly upkeep job also keeps a
crypto cache current if you've built one (it never bootstraps one on its own,
the same rule as stocks).

On the Backtest page, a crypto scanner strategy now defaults to scanner replay
(no more "crypto can't replay yet, using your watchlist" fallback), and the
daily-vs-intraday warning and paper-trading caveats apply to crypto too.

## Backtest defaults starting cash to the strategy's sleeve (2026-07-27)

The backtest's "Starting cash" now defaults to the selected strategy's sleeve
(the most that one strategy is ever allowed to deploy) instead of a fixed
$5,000. A single-strategy backtest can never put more than its sleeve to work,
so a fixed $5,000 against a $1,000 sleeve left most of the account idle and made
the account-% return look worse than the strategy actually was. It's still fully
editable — just a smarter starting point.

## Hide the regime-filter toggle on crypto strategies (2026-07-27)

The "Ignore regime filter" checkbox only affects stock strategies — the regime
filter is a stocks-only gate (S&P 500 vs its 200-day average) and the engine
never applies it to crypto. It's now hidden on crypto strategies, where it did
nothing, the same way "Flatten before close" is stock-only.

## App-wide button hierarchy (2026-07-27)

Swept the whole app so button rows read by role instead of a wall of identical
blue. Each panel/form keeps ONE filled primary (its main Save/Create/Run); every
secondary or utility action — Cancel, Refresh, Edit filters, Rename, Send test,
Sync now, Close, "show extra columns" — is now a quiet neutral outline;
destructive actions (Delete/Remove) stay red; and the existing toggle families
(mode switch, segmented filters, sort headers, range picker) were already
consistent. Nothing changed behaviourally.

## Settings: distinct bar-cache action buttons (2026-07-27)

The Run sweep / Sweep intraday / Re-rank / ⓘ buttons on the Historical bar cache
panel were all identical blue. They now read by role, matching the strategy-card
restyle: Run sweep is the filled primary, Sweep intraday an accent outline (a
second download, below the primary), Re-rank a quiet neutral outline (the light
recompute), and ⓘ a muted info toggle pushed to the end — with a divider
separating the row from the status above. Small ⭳/↻ glyphs reinforce each.

## Strategy cards: distinct action buttons (2026-07-27)

The Pause / Enable / Edit / Delete buttons on each strategy card now look
distinct instead of a row of identical blue buttons: Enable is filled green
(the "live" colour, matching the ENABLED pill), Pause is amber, Edit is a quiet
neutral outline, and Delete is red — each with a small glyph. The action row is
also separated from the strategy details by a divider so the buttons aren't
cramped against the text.

## Advanced per-strategy order-fill settings (2026-07-27)

New "Advanced — order fills" section on the strategy editor exposes how
aggressively QT prices its marketable limit orders — previously fixed constants:

- **Entry slippage %** (default 0.5) — how far *through* the market the buy limit
  is priced.
- **Exit slippage %** (default 1.0) — how far *below* the market the sell limit
  is priced.
- **Max exit slippage %** (default 1.0 = off) — set above the base to enable an
  **escalating chase**: each time an exit misses the fill, the sell price widens
  one step further down (up to the max), so a fast drop still gets out. It stays
  a limit order — QT never sends a naked market order.

Defaults reproduce the previous behaviour exactly. These affect live/paper orders
only; the backtest uses its own spread-cost input and assumes fills. (The retry
interval itself is the global ~1-minute engine tick, not per-strategy.)

## Re-rank progress bar + a freshest-riser cache check (2026-07-27)

- **Re-rank now shows real progress**, not an opaque "re-ranking…". It reports two
  phases — loading the cached bars (streamed, which also eases memory) then
  ranking the days — with a live count and a progress bar. So a long re-rank on a
  big cache looks like it's working instead of frozen.
- **New ⓘ button on the bar-cache panel** shows the freshest reconstructed riser
  (the #1 mover on the most recent cached day) with a ✓/✗ for whether its
  15-minute bars are cached — a quick "is my intraday sweep caught up to the
  latest movers?" check.

## Fix: Re-rank (and the sweep's ranking step) no longer freeze the app (2026-07-26)

Re-rank ran the heavy reconstruct — loading every cached daily bar and ranking
each day in pure Python — inline in the async task, which **blocked the whole
event loop** until it finished. On a large (Postgres) cache that looked like a
freeze: no status update, and the sweep buttons stopped responding too (their
requests couldn't be served). The reconstruct now runs in a worker thread, so
the server stays responsive — status shows "re-ranking…" and updates normally,
and other actions still work. The daily sweep's final ranking step was offloaded
the same way.

## Trading style is one choice; backtest warns when replay falls back to daily (2026-07-26)

- **Swing vs Intraday is now a single "Trading style" choice**, not two independent
  checkboxes. They're opposites — Swing holds overnight, Intraday flattens before
  the close — and enabling both was contradictory (the engine even suppressed
  flatten under swing). Picking Intraday sets flatten-before-close for stocks
  (crypto has no close); picking Swing turns it off and holds overnight.
- **The backtest now warns, prominently, when a scanner replay runs on daily
  bars for an intraday strategy.** Previously the only hint was the word "daily
  bars" in the header, so it looked like flatten-before-close was broken when it
  simply couldn't be simulated. The banner points you to run an intraday sweep
  and re-run.

## Bar-cache panel shows persisted totals, not just this run's progress (2026-07-26)

After a container redeploy the Historical bar cache panel showed all zeros and
"Last run: never" — alarming, because it looked like the swept data was gone. It
wasn't: the counters were tracked in memory (they reset with the process), while
the actual cache lives in the (durable) database. The panel now reads the real
persisted totals from the cache — **symbols cached**, **days of movers**,
**intraday bars**, and **data through** (the latest cached day) — so a redeploy
reflects what's actually there. Live per-run progress still shows while a sweep
is running.

## Strategy editor warns about two silent config traps (2026-07-26)

Two misconfigurations that quietly wreck a backtest now surface a warning in the
editor (they warn, never block):

- **Sleeve ≈ $ per trade** → only one position can ever open (a second exceeds
  the sleeve, so "Max positions" can't take effect), and a backtest stops
  trading once a losing streak leaves less cash than one full trade. The editor
  now also shows the rough number of concurrent positions the sleeve allows.
- **A tight stop-loss (<3%) with swing mode on** → holding overnight but bailing
  on a sub-3% wiggle means normal daily noise stops you out almost immediately,
  usually at a loss. Suggests widening the stop (5–8%, above ATR) or switching to
  intraday (swing off + flatten-before-close).

## Sweeps are now resilient and resumable (2026-07-26)

A long intraday sweep could stop partway (e.g. at "day 183/249") and go idle: a
request timeout or dropped connection isn't an Alpaca API error, so it escaped
the per-day handler and aborted the whole run. (A plain rate-limit was already
caught and the day skipped — so a hard stop meant something else.) Now:

- **Retries with backoff** on any fetch failure (rate-limit, timeout, network),
  so a transient hiccup no longer loses a day — or the whole sweep.
- **A day that still fails after retries is skipped, not fatal** — the sweep
  finishes the remaining days.
- **Resumable:** a re-run skips days already cached and continues where it
  stopped, instead of re-downloading everything and re-hitting the wall.

## Clearer bar-cache button descriptions (2026-07-26)

The "Historical bar cache" panel on Settings now spells out its three-step
pipeline so a novice can tell the buttons apart. A tester thought **Run sweep**
already produced the top-N risers and couldn't see why **Re-rank** existed. The
copy now numbers the steps: Run sweep downloads one daily bar for the *entire*
tradable US-stock universe (a raw dump, no risers yet); Re-rank recomputes each
day's top risers from bars already cached (no download, seconds — only needed
after changing the ranking criteria); Sweep intraday pulls 15-minute bars for
those movers so an intraday strategy can be replayed for real. Copy only — no
behaviour changed.

## Fix: intraday sweep progress now counts live (2026-07-26)

The "Intraday bars" counter sat at 0 for the whole sweep and only jumped to the
final number at the end — the live progress callback never carried the running
bar count. It now updates as each day is fetched. The status panel is also
sweep-aware: an intraday sweep shows "intraday sweep… · day 111/249 · N
symbol-days" instead of reusing the daily sweep's "of 12,971 symbols" total.

## Fix: flatten-before-close strategy gave zero trades on daily bars (2026-07-26)

The new "don't open a position on the bar we'd flatten it" guard skipped any bar
that's the last of its day — but a *daily* bar is the only bar of its day, so on
the daily-bar replay path it skipped **every** bar, producing "0 bars evaluated,
0 trades" for any strategy with flatten-before-close on. The guard now only
applies to a genuine intraday last bar (a bar that isn't also the first of its
day), so daily replay evaluates and trades normally again.

## Fix: scanner replay on an existing cache (missing intraday table) (2026-07-26)

A cache built before the intraday feature (e.g. a durable Postgres cache with
movers and daily bars already in it) didn't have the new `intraday_bars` table,
so a scanner-replay backtest errored when it went to read intraday bars — the run
appeared to do nothing. Replay now ensures the cache schema exists first
(idempotently creating only what's missing), so an older cache is healed in place
and falls back to daily bars until you run an intraday sweep.

## Backtest defaults to the strategy's own universe (2026-07-26)

The Backtest screen used to ignore the universe you set on the strategy — you had
to re-declare it by hand (tick "Scanner replay" or pick symbols), and if you
forgot, a "today's risers" strategy was silently tested against your *watchlist*
instead. Now picking a strategy preselects the right universe automatically:

- **Scanner (today's risers)** → scanner replay, with the riser count seeded from
  the strategy's own top-N (crypto risers fall back to the watchlist, since
  replay is stocks-only for now).
- **Basket** → loads that basket's symbols. **Custom** → the strategy's own list.
  **Watchlist** → the watchlist.

A banner spells out what's being tested ("universe: today's risers"), and the
manual controls remain as an explicit override for "what-if" runs.

## Scanner replay, stage 2: intraday bars — actually test an intraday strategy (2026-07-26)

Daily-bar replay couldn't test an intraday strategy: with one price per day there's
no "before the close" to flatten at, so a scalper got simulated as a multi-day
holder (positions rode overnight, and "flatten before close" silently did nothing).
Two fixes land together:

- **Rank risers by the intraday *peak*, not the close.** A stock that spiked +40%
  at 10:30am and closed flat is exactly what an intraday scanner flags — the daily
  bar's *high* captures that, so reconstruction now ranks on it. Ranking on the
  close silently dropped the pump-and-fade names these strategies live on.
- **New intraday sweep** (Settings → *Sweep intraday*) pulls 15-minute bars for the
  reconstructed movers — only those names, only their mover-days (plus a prior
  session so the day-gain baseline is real). Scanner replay then runs on the
  15-minute bars automatically, so VWAP, the entry window, trailing stops, and
  **flatten-before-close** all behave for real. Without an intraday sweep, replay
  still falls back to daily bars (and now says which it used).
- **The backtester now simulates flatten-before-close** on the last bar of each
  day (previously live-only — it never fired in any backtest), and won't open a
  position on that final bar (a scalp with no time to work).
- After your first intraday sweep, the nightly upkeep job keeps it current too.

Note: this doesn't prove your scalper is good or bad — it means it can finally be
tested on its real, intraday behavior instead of a daily-bar stand-in.

## Scanner replay: pick the riser count instantly, and keep the cache current (2026-07-26)

Built on the "store wide, narrow at read" idea, so the expensive part (downloading
bars) is decoupled from the cheap knob (how many risers per day):

- **Riser count is now a backtest knob, not a sweep setting.** The cache stores a
  generous top-50 per day; the Backtest screen has a **Risers per day (top N)**
  field (1–50). Dial it from top-3 to top-20 and the backtest re-runs
  instantly — no re-sweep, no re-download. Fewer names = only the very strongest
  movers; more = closer to a broad scanner.
- **Widen the history any time.** Re-running the sweep with more days adds the
  older days via idempotent upserts — it never re-downloads what's already
  cached — then re-ranks across the whole window.
- **Re-rank button** (Settings → Historical bar cache): re-computes the risers
  from bars already cached, in seconds, with no download. Use it after changing
  the scanner's filters, or to widen an older cache to the new top-50 set.
- **Automatic daily upkeep.** After your first sweep, QT pulls the day's universe
  bars and re-ranks the recent days every trading evening (18:00 ET). It only
  *maintains* a cache you already built, so if you don't use scanner replay it
  costs nothing.

## Fix: daily risk counters now reset on the US trading day, not midnight UTC (2026-07-26)

The **trade-rate limiter** ("max trades per day") and the **daily-loss kill
switch** measured "today" from midnight **UTC** — which is 7-8pm ET the evening
before. For 24/7 crypto that meant the bot's trade budget and its loss headroom
quietly reset in the middle of the evening's trading, right when a bad run might
be underway. Both counters now reset at **00:00 US Eastern** — the same trading
-day boundary the rest of the engine already uses — so "today" means one real
market day. Harmless for stocks (the market is shut by then either way);
important for crypto. Covered by boundary tests across daylight-saving and the
exact ET-evening rollover where the UTC date has already ticked over.

## Backtest: "Scanner replay" mode — test against each day's real risers (2026-07-26)

The backtest can now replay against **the market's actual top-10 risers on each
past day** — the names the live "today's risers" scanner would have surfaced —
instead of a fixed symbol list you type in. Tick **Scanner replay** on the
Backtest screen (the symbol picker greys out; it's stocks-only for now), and each
day only that day's cached top-10 are eligible to enter — your strategy's own
entry rules then decide. It's the closest a backtest gets to what the live engine
really does.

- Runs **fully offline** on the cached daily bars, so **run a sweep first**
  (Settings → Historical bar cache). If the cache is empty it says so rather than
  silently returning nothing.
- The results header summarises the run ("scanner replay — N days, M unique
  movers") since there's no short symbol list to show; the broad-market **SPY**
  line is still drawn for comparison.
- Fixed a day-alignment bug found in testing: cached daily bars were timestamped
  at midnight UTC, which the engine reads as the *previous* trading day — that
  misalignment would have quietly let every symbol through the daily filter.
  Bars are now stamped inside the trading day so the "day's movers" gate is
  applied to the right day.

## Bar cache: "Run sweep" button in Settings (2026-07-26)

Settings now has a **Historical bar cache** panel: a **Run sweep** button that
kicks off the universe daily-bar sweep + movers reconstruction (no more browser
console), with live progress — symbols saved, batches, days reconstructed, last
run — and the cache backend in use (local SQLite, or your Postgres host). Bad
DB connections or Alpaca auth errors surface right there.

## Backtest groundwork: historical universe sweep + movers reconstruction (2026-07-26)

Laying the data foundation for the upcoming "scanner replay" backtest. Alpaca
has no historical *movers* endpoint, so to ask "what would the scanner have
surfaced last March?" QT now rebuilds that answer from raw price history.

- A new **sweep** downloads about a year of daily bars for the whole tradable
  US-stock universe (real exchanges only — OTC/pink-sheet junk excluded, same
  as the live scanner). It works in batches, saving as it goes and skipping any
  batch the broker rejects, so a hiccup never aborts the whole run.
- A **reconstruction** step then replays each past day and recomputes that day's
  **top risers** — the biggest % gainers that clear the scanner's usual price,
  change, and dollar-volume floors — and stores them.
- Two new endpoints drive it: **POST `/api/barcache/sweep`** starts the run in
  the background (only one at a time) and returns straight away, and **GET
  `/api/barcache/status`** reports progress plus which cache database is in use
  (SQLite or your Postgres — host only, never the password). Starting a sweep
  also creates the cache tables, so a successful call doubles as a check that
  your cache-DB connection works.

This is backend + data only — no UI yet, and the sweep itself must be run on
your own instance (against real Alpaca and your database).

## Strategies: per-strategy share-price band (2026-07-26)

New entry rules **Min share price** and **Max share price ($)**. A strategy will
only buy symbols whose price sits in that band — e.g. set Max to 10 to trade
only movers **under $10**, or a Min to avoid sub-$1 names. It narrows this
strategy's universe on top of the scanner's own price floor; 0 on either side
means no limit that way. (Applies to the live engine's entry decision.)

## Strategies: entry window is a proper time picker with an on/off toggle (2026-07-26)

The entry-window fields were free-text, so you could type an ambiguous value like
"0930" that wouldn't match the HH:MM format the engine expects. They're now native
**time pickers** (clock selection, always valid HH:MM), gated by a **"Limit entries
to a time window (ET)"** checkbox — untick it and the window is off (entries any
time the market is open). That's the easy way to turn it off for crypto, which
trades 24/7.

## Journal: separate buy and sell rows (2026-07-26)

The journal used to collapse a whole position onto one line (entry price + exit
price + P&L together). Now each position shows as **separate rows**: a **▲ Bought**
row and, once it exits, a **▼ Sold** row, sorted by time. Each row shows the
position's **status** (open / closed), and expanding a Sold row **links back to
the buy** it closes (quantity, entry price, entry time, realized P&L). Rejected
decisions stay a single **⊘ Rejected** row. (One buy per position today — QT
doesn't scale into a position, so a sell maps to exactly one buy.)

## Fix: crypto trades were wrongly auto-closed by reconciliation (2026-07-26)

A real bug: crypto positions were being closed within minutes of opening, with
"reconciled: position no longer held at broker" and $0 P&L. Cause — QT stores
crypto as `AVAX/USD` but Alpaca's positions endpoint returns it slash-less
(`AVAXUSD`), so the reconciler couldn't match them and assumed the position had
vanished. Symbol matching is now slash-insensitive, so a held crypto position
stays open. (Stocks were never affected.)

## Strategies: "max gain today" entry ceiling (2026-07-26)

A new optional entry rule: **Max gain today (%)**. Momentum buys strength, but a
stock already up 20%+ is often a blow-off top about to reverse — chasing it (as
the engine did with CONL at +22%) means buying near the peak. Set a ceiling
(e.g. 10) and the bot **skips anything already up more than that today**; 0
leaves it off. The "Momentum — stocks, swing (recommended)" preset now defaults
this to 10. Existing strategies keep their rules until you edit and save them.

## Strategies: default entry window starts at the market open (2026-07-26)

Stock strategy presets (and new custom strategies) now default the entry
window to **09:30–15:30 ET** instead of 10:00–15:30 — so the bot can enter
risers **from the start of the trading day** rather than sitting out the first
half hour and buying in late, after a move has already run. (Trade-off: the
first ~30 minutes are the most volatile with the widest spreads on the free
feed.) You can still set any window per strategy, and crypto stays 24/7.
Existing strategies keep their saved window until you edit and save them.

## Journal: timestamp column + filter out rejected noise (2026-07-26)

- **Time column, leftmost, in your local time.** Every journal entry now shows
  when it was logged — including rejected ones — as the first column, formatted
  in your system's timezone (not UTC).
- **Filter by outcome.** An All / Trades / Rejected toggle. "Trades" shows only
  the actual buys and sells (open + closed); "Rejected" shows only the blocked
  decisions. The filter runs server-side, so hiding the (often numerous)
  rejected rows can't crowd real trades out of the row limit.
- **Filter by asset class.** An All / Stocks / Crypto toggle too. It composes
  with the outcome and mode filters (e.g. crypto + trades only).

## Watchlist: sort by any column + filter by asset class (2026-07-26)

- **Click any column to sort** — Symbol, Type, Price, Today, 30-day, Daily move,
  or vs-200d-avg. Click again to flip the direction (an ▲/▼ shows which column
  and way). Numeric columns default to high→low; empty ("—") values always sink
  to the bottom.
- **Filter by asset class** — an All / Stocks / Crypto toggle to see just one
  market at a time. The sort you picked carries across the filter.

## Scanner: stock volume floor uses a full session, not a partial day (2026-07-18)

The stock "$ volume" (and the min-volume floor it feeds) now uses the **last
completed trading session** — a stable full day. Previously, while the market
was open it used *today's* bar, which is only partial and grows through the
session, so a stock could fail the floor at 10am and pass at 3pm purely from
accumulation. Now the floor is a consistent full-day liquidity gate (it falls
back to today's bar only if the prior session's volume is unavailable). This
mirrors crypto, which uses a rolling 24-hour total. Stocks stay in Eastern
time; crypto has no timezone boundary.

## Fix: crypto scanner was only reading a couple of coins (2026-07-18)

The rolling-24h crypto change had a bug: it fetched hourly bars with a
`limit`, but Alpaca caps that limit across **all** symbols combined, not per
symbol — so the first coin or two consumed the whole budget and every other
pair came back with no/partial data. That showed up as "scanned 2 symbols"
and volumes reading ~$0. Fixed by fetching bars over a **time window** (the
last ~25 hours) with pagination, so every pair gets its full 24h of data and
the `$ volume` numbers are real again.

## App icon (2026-07-18)

QT now has an icon — a blue "QT" monogram badge — shown in the browser tab
(favicon), at the top of the README on GitHub, and as the container icon in
unraid / Docker (the unraid template already points at it). Source is
`frontend/public/favicon.svg`; a 256×256 `frontend/public/icon.png` is the
raster used by unraid and as the PNG/apple-touch fallback.

## Strategies: custom symbol universe + clearer asset-class scoping (2026-07-18)

- **"Specific symbols" universe.** A strategy can now target a **hand-picked list
  of symbols** instead of the scanner, watchlist, or a basket — pick exactly the
  tickers you want (e.g. just SPCX). The engine trades only those, your entry/exit
  rules still apply, and there's no need to create a whole basket for a one-off.
- **Asset class made explicit.** The editor now states plainly that a strategy's
  universe is scoped to its asset class — a **crypto strategy draws only from the
  crypto** scanner/watchlist/symbols and a **stock strategy only from stocks**,
  never the other. The symbol search in the custom universe is filtered to match.

## Scanner: crypto uses a rolling 24-hour window (2026-07-18)

Crypto "Today %" and "$ volume" are now measured over a **rolling 24 hours**
instead of the 00:00-UTC calendar day.

- **Why.** Crypto trades 24/7 with no real "close," so the old UTC-day bar meant
  the scanner effectively went blind to crypto for the first hours of each UTC
  day — the fresh bar hadn't accumulated enough volume to clear the floors yet,
  and the % move was measured from a near-flat open. A rolling 24h has **no
  timezone boundary at all** and matches the "24h change" every crypto exchange
  and price site quotes.
- **What you'll notice.** Crypto results are stable through the day instead of
  vanishing after midnight UTC, and the numbers line up with what you'd see on
  Coinbase/CoinGecko (still a feed *slice*, so smaller than the true market).
- Stocks are unchanged — they keep using the real trading session in Eastern
  time.

## Scanner: "+ Watch" is now a toggle (2026-07-18)

The Scanner's per-row **+ Watch** button now reflects — and changes — whether a
symbol is already on your watchlist.

- **Two states.** If a symbol isn't watched, the button reads **+ Watch**
  (filled blue) and clicking adds it. If it's already watched, the button reads
  **✓ Watched** (a calmer, muted blue) and clicking **removes** it — hovering
  hints it's removable ("Unwatch"). No more accidentally re-adding something you
  already pinned, and you can un-pin without leaving the Scanner.
- **Stays in sync.** The button state is driven by your real watchlist, so a
  symbol you pinned earlier already shows as **✓ Watched** when the Scanner
  loads. Stock and crypto tickers are tracked separately.

## Scanner: separate stock & crypto filters (2026-07-18)

Stocks and crypto now have **their own filter sets** instead of sharing one.

- **Why.** A single volume/price floor can't serve both: a $5M volume floor is
  right for stocks but starves crypto (whose volume resets at 00:00 UTC), and
  the $1 stock price floor wrongly excludes sub-$1 coins like DOGE. So the
  Scanner's Edit-filters panel now has a **Stocks** block and a **Crypto** block,
  each with its own min price, max price, min gain, and min $ volume. Rows-per-
  list and the "never trade" exclusions stay shared.
- **Sensible defaults per class.** Stocks: $1 price / $5M volume / 2% gain.
  Crypto: no price floor / $1M volume / 1% gain.
- **Nothing to redo.** Any existing saved filters are migrated automatically —
  your old single set is copied onto both classes, and you can differentiate
  them from there.

## Scanner: honest empty states + market-closed labeling (2026-07-18)

The scanner now explains itself instead of showing bare results or a blank
"nothing passes."

- **"Market closed" label.** Stock movers reflect the **last trading session**
  even on a weekend/holiday, so the Stocks panel now says so plainly — no more
  mistaking Friday's movers for live Saturday prices. (Crypto trades 24/7, so it
  has no such label.)
- **Why a panel is empty.** Instead of "Nothing passes the filters right now,"
  an empty panel reports **how many symbols were scanned and the strongest mover
  seen** — e.g. "Scanned 22 symbols — the strongest was ETH/USD at +0.42%, which
  didn't clear your filters." So you can tell the difference between *a quiet
  market* and *filters set too tight*, on your own instance, without guessing.

## Backtest & strategy UI polish (2026-07-18)

Readability and clarity fixes across the trading screens.

- **Backtest form, tidier.** The controls are grouped into *what* to test
  (strategy + a now-wider symbol search) and *how* to test it (history, bar
  size, cash, spread), so fields line up instead of scattering around the tall
  symbol picker.
- **Backtest "Trade log".** The results table is now a **time-ordered log of
  every buy and sell** — date on the left, one row per action. Each buy shows
  *why it bought* (the entry rule that fired, e.g. "up 5.2% today, above VWAP")
  and each sell shows its exit reason and the trade's P&L. Previously each
  round-trip was one row that only showed the exit reason.
- **Live sleeve-allocation readout.** Editing a strategy now shows the **sum of
  all strategy sleeves against your live Alpaca equity**. Over-allocating on
  purpose is fine and clearly explained: sleeves may overlap, whichever strategy
  trades first draws the shared cash, and the no-leverage rail still caps total
  spending at your real balance — nothing borrows.
- **Strategies grouped by state.** The Strategies list is now split into
  **Enabled** (on top) and **Disabled / drafts** sections, and an enabled
  strategy's badge **glows** with a green-edged card — so which strategies are
  armed to trade is obvious at a glance. (The engine still has to be on for them
  to act.)

## Themed baskets + top-N ranking universe (2026-07-18)

Build strategies by **theme/sector** instead of hand-picking tickers every time.

- **Baskets.** A new **Baskets** tab holds named symbol groups. QT ships a
  curated starter set — Defense, Banking, Gold & Mining, REITs/Property, Big
  Tech, Semiconductors, Energy, Healthcare, and a Sector-ETFs basket — of real,
  liquid, well-known tickers. Create your own, rename, delete, and add/remove
  symbols with the same ticker/company search used everywhere else.
- **Honest by design.** Baskets are **curated lists, not a sector database.**
  Alpaca has no sector/industry classification on this plan, so these lists are
  hand-picked and yours to edit; they drift as companies change. The UI says so.
- **Strategy universe "basket".** Point a strategy at a basket, choose how to
  rank its members — today's % move, 30-day return, or relative strength (vs the
  200-day average) — and how many to take (**top N**). The live engine ranks the
  basket each cycle and considers the top N (your entry rules still apply). This
  is how "top 10 from Defense" works.
- **Backtest from a basket.** One click loads a basket's symbols into the
  backtest (capped at 25, with a warning if trimmed) so you always see exactly
  what's tested. Stated plainly: a backtest tests the **whole basket** over
  history — it can't reconstruct the historical daily top-N, so **top-N ranking
  is a live feature only.** Dividend-yield ranking is out of scope for now.

## About page — build identity, changelog & roadmap (2026-07-18)

A new **About** tab answers "which build am I running, what changed, and where
is this going?"

- **Which build.** Shows the app version, license (GPLv3), a link to the
  GitHub repo, and — importantly — the **exact commit and build date** this
  container was made from, so a bug report can name the precise build. (Locally
  it falls back to your working commit, or "dev".)
- **What changed.** Renders this changelog itself, straight from the maintained
  `docs/CHANGELOG.md` — so it's always current, never a separate copy that can
  drift.
- **Roadmap.** A new plain-English [roadmap](roadmap.md) of every phase (0–6),
  what's shipped versus planned, sourced the same way from `docs/roadmap.md`.

## CI security scanning + release hygiene (2026-07-18)

- **Dependabot** now watches the Python, npm, and GitHub Actions dependencies
  and opens weekly update PRs.
- **Image vulnerability scanning.** Every published container image is scanned
  with Trivy in CI and the build fails on any HIGH/CRITICAL vulnerability, with
  a `.trivyignore` allowlist for accepted exceptions.
- **Don't auto-update the live bot.** The README now warns against tools like
  Watchtower auto-pulling `:latest` (a surprise restart mid-trade is dangerous)
  and recommends pinning a version tag and updating deliberately.

## Market-calendar correctness + nightly DB backups (2026-07-18)

- **Half-days and holidays respected.** The daily summary used to fire on a
  fixed 4:10pm-ish schedule and would post a meaningless "0 trades" on market
  holidays. It now checks Alpaca's trading calendar and stays quiet on days the
  market didn't open. (Flatten-before-close was already correct — it reads the
  real closing time from Alpaca, so it handles early-close days on its own.)
- **Automatic database backups.** QT snapshots its database (config, encrypted
  keys, trade journal) nightly and shortly after each start, keeping the last 7
  in `/data/backups/`. It uses SQLite's online backup, which is safe to run
  while the app is live. The disposable bar cache is not backed up. Restore is a
  simple file swap — steps are in the
  [data-persistence guide](data-persistence.md).

## Graceful shutdown + engine heartbeat/watchdog (2026-07-18)

- **Won't die mid-order.** When the container is asked to stop, QT sets a
  shutdown flag (no new positions open from that moment) and waits — up to 20
  seconds — for any in-flight engine tick to finish, so an order that's already
  been submitted is never abandoned between "placed" and "confirmed".
- **Heartbeat.** Every healthy engine cycle stamps a "last tick" time, shown on
  the dashboard (green when fresh, amber when stale) and in the status API.
- **Watchdog.** If the market is open and the engine hasn't ticked in over 5
  minutes, QT sends a single Slack alert (no spam) so a silently-stalled engine
  doesn't go unnoticed. It alerts again only after recovering and stalling anew.

## Crash recovery: reconcile with Alpaca on startup (2026-07-18)

If QT is stopped at the wrong moment — power cut, container restart, a crash
between placing an order and hearing back — the journal and the broker can drift
apart. QT now reconciles them on boot and every 15 minutes:

- **Exit we missed?** If the journal thinks a position is open but Alpaca no
  longer holds it, the exit filled while QT was down. QT closes it in the
  journal (marked "reconciled") at the last price it knew, so stats stay honest.
- **A position QT doesn't recognise?** It alerts (log + Slack) and leaves it
  alone — it never silently adopts a position, since it can't know which
  strategy it belonged to.
- **An entry it never confirmed?** It checks the order: filled → finalise it;
  still working → wait; dead → mark it rejected.

This only runs in paper mode (shadow places no real orders).

## Data-loss guard: warns when `/data` isn't persistent (2026-07-18)

QT can now tell when its data folder isn't a real, persistent location — the
exact silent failure that once wiped a container's config, API keys and trade
history after an update.

- **Startup detector.** On boot QT checks whether `/data` is a genuine mounted
  volume or a throwaway spot inside the container. If it's throwaway, it logs a
  loud error, sends a Slack alert (if configured), and shows a **red banner** in
  the UI: your data will be lost on the next update, with a link to the fix.
- **No more masking.** The container image no longer auto-creates a hidden
  "anonymous" volume that made a wrong volume mapping look like it was working.
- **"Keys can't be decrypted" is now explained,** not a crash: if the database
  has saved API keys but the encryption key file is missing, QT says so plainly
  and tells you how to recover.
- **Clearer setup docs.** The README, the unraid template, and a new
  [data-persistence guide](data-persistence.md) spell out that the volume is
  `your-server-folder : /data` — and warn against auto-updating the live
  container (e.g. Watchtower) mid-trade.
- The detector is careful: it only warns when it's sure, so it never nags on a
  normal developer machine.

## Backtest trade detail moved below the chart (2026-07-18)

Follow-up to the readout work: the per-day trade description was still cramped
into the fixed strip above the chart, so a busy day's text ran off the right
edge (hidden behind an ellipsis) and the bottom row's descenders were clipped.
There's no fixed height that both fits variable, multi-trade text and keeps the
chart from moving — so the trade detail now lives **below** the chart, where it
wraps to as many lines as the day needs and is read in full. Its growth pushes
the legend down, never the chart. The strip above stays put with just the date
and each line's value (always two rows, so it never clips or shifts). Verified:
readout doesn't clip, trade text isn't truncated, chart top moves 0px between a
busy day and a quiet one.

## Steadier chart hover readout (2026-07-18)

The strip above the charts that shows the date and each line's value used to
churn as you moved the cursor: text reflowed and numbers jumped sideways, so a
figure you were trying to read kept sliding out from under your eye. Sometimes
a scrollbar appeared on the right — but it was unreachable, because the readout
blanked the instant the mouse left the chart to go grab it.

- **Every value now has its own fixed slot.** Date, each series (with its
  colour swatch) and its value all live in a grid that never reflows. Numbers
  are right-aligned with fixed-width digits, so only the digits change as you
  sweep — the layout stays put and a specific number holds its position.
- **No more scrollbar.** The readout always fits its content; nothing scrolls.
- **The long trade description got its own reserved line** below the numbers
  (▲ bought / ▼ sold, size, price, P&L, exit reason). It's the item that used
  to shove everything around; now it's on a single line that truncates with
  "…" if unusually long, with the full text on hover. The numbers above it no
  longer move when a trade happens.
- **The readout is now "sticky."** After you move off the chart it keeps
  showing the last day you hovered instead of going blank, so your eye can rest
  on a value. It updates again the moment you move back over the chart.
- Same treatment on the watchlist price chart (price / date / change).

## Readable backtest charts (2026-07-17)

- **Fixed: the same asset was drawn twice.** For a crypto strategy the
  "broad market" benchmark was hardcoded to BTC/USD — so a BTC/USD backtest
  charted BTC/USD as both "the symbol you tested" and "the market", with two
  legend entries reading *Hold BTC/USD*, disagreeing slightly because they
  were sampled differently. The market line is now skipped when it's the same
  asset being traded (which also saves an API call). A basket like BTC+ETH
  still gets a BTC market line, because "hold the basket" and "hold BTC" are
  genuinely different facts.
- **Hover the chart** for the date and every line's value at that point,
  colour-matched to the legend — no more decoding lines by eye.
- **Trade markers**: ▲ where the strategy bought, ▼ where it sold, drawn on
  its equity line. Hovering a marker shows the size, price, P&L and the exit
  reason, so you can see *where* in the window the trades happened.
- Clearer labels: "This strategy" / "Buy & hold X" / "Broad market (X)".

## Watchlist stats & price history (2026-07-17)

The watchlist now answers "is this symbol worth trading, and can my settings
even survive it?" at a glance:

- **30 day** — medium-term momentum, closer to a swing strategy's horizon
  than today's noise.
- **Daily move ([ATR](https://www.investopedia.com/terms/a/atr.asp))** — how
  much this symbol typically moves in a day, gaps included. The most
  decision-relevant number on the page: a trailing stop tighter than ATR will
  shake you out of good trades for no reason.
- **vs 200-day average** — the same trend test the regime filter applies to
  the S&P 500, per symbol.

Columns are toggleable, each explained by a tooltip. They're computed from
daily bars fetched **once per day** and cached, and if that history fetch
fails the prices still show — only the extra columns go quiet.

**Click any ticker** for its full price history (as far back as the data plan
allows — roughly 2016 for stocks) with 1M/6M/1Y/5Y/Max ranges. **Hover the
line** and the price, date, and change-from-start track your cursor.

## Symbol search, honest backtest metrics (2026-07-16)

**Type a company name, not a ticker.** Every place you used to type raw
symbols — watchlist, backtest, the scanner's exclude list — now autocompletes
on **ticker or company name** ("nvidia" finds NVDA). It's backed by a local
copy of Alpaca's ~11,000 tradable symbols, refreshed daily, so search is
instant, costs no API calls, and works even if Alpaca is unreachable. Adding
a known symbol no longer needs a live quote check either. Sync status and a
manual "Sync now" button live in Settings.

**The backtest stops flattering itself.** Two additions after a real result
was easy to misread:

- **Buy-and-hold benchmark of the symbols you actually tested**, not just
  SPY. If you backtest NVDA, the honest question is "would I have done better
  just holding NVDA?" — now the chart answers it, with the broad market shown
  as a secondary line.
- **Capital deployment**: how much of your account was ever really invested,
  how long it held anything, and the return on the money actually used. A
  strategy risking $200 of a $5,000 account can post a great trade record and
  a ~1% account return — those are different facts, and the UI now says so
  instead of letting them blur.

## Phase 2.5 — Minimal backtester (2026-07-13)

A new **Backtest** tab replays any saved strategy over up to two years of
historical prices — using the *same* decision code the live engine runs, so
the test can't lie about what the bot would do. You get net P&L after
[spread](https://www.investopedia.com/terms/s/spread.asp) costs, win rate,
[profit factor](https://www.investopedia.com/terms/p/profit_factor.asp),
[max drawdown](https://www.investopedia.com/terms/m/maximum-drawdown-mdd.asp),
an equity curve charted against buy-and-hold SPY/BTC, and every simulated
trade with its reason. Honest limits are stated in the UI: it replays a fixed
symbol list (not the scanner's historical daily picks), and past performance
predicts nothing — a backtest exists to kill bad ideas cheaply.

## Phase 2 (in progress — July 2026)

The trading engine. Google Sign-In in front of everything, database
migrations, strategies you configure from presets, a
[regime filter](https://www.investopedia.com/terms/m/movingaverage.asp) that
keeps the bot out of falling markets, a benchmark scoreboard that honestly
compares the bot against "just buy and hold", a zero-risk **shadow mode**
that journals every trade the bot *would* make without placing orders, and
finally simulated ([paper](https://www.investopedia.com/terms/p/papertrade.asp))
order execution with strict risk rails.

## Phase 1 — Market scanner & watchlist (2026-07-13)

The app can now *see* the market:

- **Scanner**: finds today's biggest risers among US stocks (via Alpaca's
  movers screener) and crypto (computed from snapshots of every tradable
  USD pair). You control the filters visually: minimum price, minimum
  [dollar volume](https://www.investopedia.com/terms/v/volume.asp) (so the
  bot avoids illiquid symbols that are hard to sell), minimum % gain, and
  an exclude list.
- **Watchlist**: pin symbols you always want considered, with live prices
  and mini trend charts.
- Results are cached briefly so the UI can never exceed Alpaca's
  [API rate limits](https://en.wikipedia.org/wiki/Rate_limiting).

## Phase 0 — Walking skeleton (2026-07-13)

The foundation:

- Web app (Python/[FastAPI](https://fastapi.tiangolo.com/) backend,
  [React](https://react.dev/) frontend) in a single Docker container for unraid.
- Setup wizard that verifies your [Alpaca](https://alpaca.markets)
  [paper-trading](https://www.investopedia.com/terms/p/papertrade.asp) keys
  and stores them [encrypted at rest](https://en.wikipedia.org/wiki/Data_at_rest#Encryption).
- Status dashboard: account equity/cash, market open/closed, and a permanent
  "PAPER MODE" banner.
- GitHub Actions build the Docker image automatically on every push.
