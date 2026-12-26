# What moves crypto, and what we could not find (2026-12-26)

The research behind the **Crypto trend (BTC + ETH)** template. None of this is
financial advice, and none of it is proof about the future.

## The hurdle

| | round trip |
|---|---|
| Alpaca fee, measured (0.226% a side) | 0.45% |
| spread and slippage, measured on 4,918 fills | 0.45% |
| **a trade must gain this much to break even** | **0.90%** |

By coin, the spread part was 0.24% for ETH, 0.25% for BTC, 0.33% for SOL, 0.35%
for XRP and DOGE, 0.4-0.6% for most others, 0.76% for UNI, 0.89% for SHIB and
1.11% for PAXG. Small gains on small coins cannot be captured at these costs,
however good the signal.

## Triggers tested

Average move in % after the trigger, before costs, buying at the next hour's
price. Hourly prices from Binance, 31 coins. "Early" is March 2020 to mid-2024,
"middle" is mid-2024 to the end of 2025. The triggers and the periods were fixed
before looking at any result. A trigger is only interesting if it keeps its sign
in all three periods and beats "no trigger at all".

**Expected before a rise**

| trigger | 4 h: early | middle | 2026 | 72 h: early | middle | 2026 |
|---|---|---|---|---|---|---|
| up today, top 5 (what QT buys) | +0.09 | +0.01 | -0.03 | +1.11 | +0.08 | -0.29 |
| up 2-8% in 24 h | +0.07 | +0.02 | -0.02 | +0.72 | +0.13 | -0.39 |
| new 20-day high | +0.25 | +0.23 | +0.06 | +3.43 | +1.43 | +1.18 |
| new 55-day high | +0.36 | +0.29 | -0.07 | +4.79 | +1.99 | +0.70 |
| new 20-day high on double volume | +0.26 | +0.33 | +0.11 | +4.43 | +2.60 | +0.77 |
| new 20-day high after a very quiet spell | +0.16 | +0.18 | +0.42 | +0.79 | +1.73 | +3.90 |
| strongest fifth over 7 days | +0.10 | +0.02 | -0.02 | +1.22 | +0.29 | -0.38 |
| strongest fifth over 28 days | +0.07 | +0.02 | -0.04 | +1.13 | +0.22 | -0.78 |
| the same, while BTC is above its 50-day average | +0.14 | +0.03 | -0.01 | +2.22 | +0.25 | -0.08 |
| crash of 3 sigma in 24 h | +0.48 | +0.47 | -0.20 | +0.36 | +3.99 | -0.80 |
| hourly RSI below 20 | +0.37 | +0.24 | +0.17 | +1.43 | +1.15 | +0.97 |
| unusually aggressive buyers | +0.04 | +0.04 | -0.01 | +0.47 | +0.52 | -0.66 |
| funding rate negative | +0.03 | +0.01 | -0.02 | +0.89 | +0.22 | -0.60 |
| BTC up 2% in 4 h, the coin has not followed | +0.11 | -0.03 | +0.36 | +2.33 | +0.19 | +1.13 |
| coin above its 50-day average | +0.04 | +0.03 | -0.02 | +0.94 | +0.32 | -0.24 |
| BTC above its 50-day average | +0.09 | +0.00 | +0.01 | +1.66 | +0.03 | +0.26 |
| *any hour, no trigger at all* | +0.04 | +0.00 | -0.02 | +0.75 | +0.10 | -0.42 |

**Expected before a fall**

| trigger | 4 h: early | middle | 2026 | 72 h: early | middle | 2026 |
|---|---|---|---|---|---|---|
| new 20-day low | +0.01 | -0.02 | -0.10 | +0.93 | +1.15 | -0.49 |
| coin below its 50-day average | +0.01 | -0.02 | -0.01 | +0.28 | -0.29 | -0.38 |
| BTC below its 50-day average | -0.02 | +0.01 | -0.04 | -0.33 | +0.19 | -1.02 |
| both below their 50-day averages | -0.02 | +0.01 | -0.04 | -0.36 | +0.19 | -1.00 |
| funding rate overheated | +0.07 | +0.26 | - | +1.55 | +2.57 | - |
| BTC down 2% in 4 h, the coin has not followed | +0.39 | -0.15 | -0.15 | +2.66 | +1.32 | +1.08 |
| unusually aggressive sellers | +0.00 | -0.03 | -0.01 | +0.30 | +0.02 | -0.18 |
| up more than 15% in 24 h | +0.42 | +0.18 | -0.10 | +4.54 | +0.65 | +0.22 |
| fewer than 30% of coins above their average | 0.00 | -0.01 | -0.04 | -0.07 | +0.01 | -0.74 |
| triple volume, closing near the low | +0.45 | +0.12 | +0.04 | +4.26 | +1.15 | -0.70 |
| *any hour, no trigger at all* | +0.04 | +0.00 | -0.02 | +0.75 | +0.10 | -0.42 |

Two more used open interest (the number of open futures contracts). Data was only
collected for some coins, too little to say anything, so they are not shown.

In plain words:

- **Within 4 hours: nothing.** No trigger moved price by even 0.5%, against a cost
  of 0.90%.
- **Before a rise:** new highs are the best candidate, and the effect takes days. It
  was strong until 2024 and has been weaker since. In 2026 **no** trigger predicted
  a rise by more than chance could explain.
- **Before a fall:** nothing was reliable. New lows, aggressive selling and
  overheated funding did not predict falls. The nearest thing is Bitcoin sitting
  below its own trend, and even that failed in the middle period. It helps by
  keeping you out of long declines, not by calling the drop.

## All signals combined

A model given every signal at once did find something: its buy signals gained
+1.71% over 72 hours on data it had not seen, against -0.2% to +0.6% for the same
model trained on scrambled data. The largest single input was how far BTC was from its
50-day average. **Traded as a portfolio with costs and position limits, it lost
29-45% in 2026.** It was dropped.

## What survived

Hold BTC and ETH while each is in an up trend, otherwise hold cash.

- It does not hang on one lucky number: single averages from 30 to 80 days nearly
  all made money in each test period. (The first of those includes early 2021, a
  strong rise. Started in June 2021 instead, the rule lost money until 2023.)
- Doubling the costs left every period positive (checked on the 50-day version).
- **Acting a day late** still made money from 2023 on, but turned the loss of
  June 2021-22 from 11% into 35%. Speed matters when a market is falling.
- Sliding the holdings of a near-identical version to random dates 1,000 times, the
  real timing beat 96% of them. That is encouraging, not proof: about a dozen
  strategies were compared on the same history before this one was chosen.
- Alpaca's daily prices gave the same in/out answer as Binance's on 99.9% of days.

Results, year by year and including the losing ones, are in the template's notes.

## Known weak spots

- The coins tested are the ones listed today, so coins that died are missing. That
  flatters anything that buys small coins. BTC and ETH are barely affected.
- 2026 is one year, and mostly a falling one.
- Paper fills may differ from real ones.
