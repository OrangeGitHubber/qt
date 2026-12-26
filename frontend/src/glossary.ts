// Every configurable market term gets a plain-English explanation and a link
// to a reliable source — the UI must teach as it configures.
//
// Style: `explain` is rendered as plain text, so reserve capitals for genuine
// acronyms and proper nouns (MACD, VWAP, ATR, RSI, SPY, IEX, ET…) — never for
// emphasis. Keep it consistent across every entry.

export interface GlossaryEntry {
  term: string;
  explain: string;
  url: string;
}

export type InfoKey = keyof typeof GLOSSARY;

export const GLOSSARY: Record<string, GlossaryEntry> = {
  decision_fidelity: {
    term: "Decision fidelity",
    explain:
      "Given the same history, did the backtest pick the same symbols on the same days as the engine really did, and leave for the same reasons? Because the entry, exit and safety-rail code is literally shared between the live engine and the backtester, the two cannot disagree about strategy logic — so a mismatch here means the replay saw a different MARKET: missing bars, a different day boundary, an indicator read off the wrong series. This is the half that should reach near-perfect agreement and then stay there; if it doesn't, that's a bug to fix rather than a setting to tune.",
    url: "https://www.investopedia.com/terms/b/backtesting.asp",
  },
  execution_fidelity: {
    term: "Execution fidelity",
    explain:
      "Given the same decision, how far did the real fill sit from the simulated one? This measures the cost model — spread, slippage and fees — rather than the strategy. Unlike decision fidelity it never becomes 'solved': it depends on your broker, your symbols and your order sizes, so an illiquid small-cap mover will always slip more than Bitcoin. The number it produces is meant to be typed back into the backtest's spread setting, so future backtests stop being optimistic by a known amount.",
    url: "https://www.investopedia.com/terms/s/slippage.asp",
  },
  fidelity_buckets: {
    term: "Matched, missed, invented, blocked",
    explain:
      "Every decision either side made lands in one of four buckets. Matched: both took the trade. Missed by the backtest: the engine really traded it and the replay didn't — usually missing bars for that day. Invented by the backtest: the replay took a trade that never happened, which is the one that should worry you. Blocked by a rail: the engine WANTED the trade and a safety rail refused it (daily loss cap, trade-rate limiter, wash-sale guard, no cash) — that is not a backtest error, and it is counted separately so it can't be mistaken for one.",
    url: "https://www.investopedia.com/terms/b/backtesting.asp",
  },
  fidelity_segments: {
    term: "Segmented comparison",
    explain:
      "A replay uses ONE configuration. Edit a strategy — or the basket it points at — while it is trading, and no single configuration is faithful to all of those trades: the ones before the edit ran on settings the replay isn't using. So the window is cut at the moments the configuration changed, and each stretch is replayed with the settings that were actually live during it. What that cannot do is carry state across a cut: every stretch starts with fresh cash and no open positions, which real trading did not. A stretch beginning with a full wallet has room the live account did not, so the replay tends to look freer than reality — and a trade opened in one stretch and closed in another is beyond all of them, which is why those are counted and set aside rather than scored.",
    url: "https://www.investopedia.com/terms/b/backtesting.asp",
  },
  fidelity_sample: {
    term: "Enough trades to judge",
    explain:
      "Below roughly 30 matched trades the differences are anecdotes, not measurements — one unusual fill moves the whole picture. The same discipline the optimizer applies to its own winners: a result out of five tries means far less than one out of five hundred. The report says when it hasn't got enough rather than printing a confident percentage over a handful of trades.",
    url: "https://www.investopedia.com/terms/s/samplesize.asp",
  },
  concurrent_symbol: {
    term: "Share a symbol with other strategies",
    explain:
      "Normally the whole account holds at most one position per symbol — whichever strategy buys first owns that name, and the others are blocked out of it. Turn this on and this strategy may take its own position in a symbol another strategy already holds, which is what you want if two strategies have genuinely different reasons to own it. It still can't stack a second position on one it already holds, and it does NOT relax the wash-sale guard or the cooldown after a loss: those protect the whole account. Worth knowing that you then hold the name twice, so your real exposure to it is the sum.",
    url: "https://www.investopedia.com/terms/d/diversification.asp",
  },
  unrealized_pnl: {
    term: "Unrealized P&L",
    explain:
      "What your open positions are up or down right now, marked at live prices. It is a paper figure: it moves every tick and only becomes real when you sell. Kept separate from realized P&L for that reason, never added to it.",
    url: "https://www.investopedia.com/terms/u/unrealizedgain.asp",
  },
  trailing_stop: {
    term: "Trailing stop",
    explain:
      "A sell trigger that follows the price up: if the price falls X% from its highest point since you bought, sell. Locks in gains while giving the trade room to run.",
    url: "https://www.investopedia.com/terms/t/trailingstop.asp",
  },
  stop_loss: {
    term: "Stop-loss",
    explain:
      "A hard floor: if the price drops X% below what you paid, sell immediately. Your maximum planned loss per trade. QT requires one on every strategy. If the ATR stop is switched on it REPLACES this figure — the stop then follows the symbol's own volatility, and this percentage is kept only as the fallback for when ATR can't be worked out.",
    url: "https://www.investopedia.com/terms/s/stop-lossorder.asp",
  },
  take_profit: {
    term: "Take-profit",
    explain: "A target: once the trade is up X%, sell and bank the gain. 0 disables it.",
    url: "https://www.investopedia.com/terms/t/take-profitorder.asp",
  },
  trend_vote: {
    term: "Daily trend",
    explain:
      "Compares the last finished day's price with six averages (30, 40, 50, 60, 70 and 80 days). Buys when the price is above at least 4 of them, sells when it is above 2 or fewer, and does nothing at 3. Slow on purpose: about 13 trades a year for BTC and ETH together, so fees stay small. Expect about two losing trades for every winner — the winners are meant to be much bigger.",
    url: "https://www.investopedia.com/terms/m/movingaverage.asp",
  },
  macd: {
    term: "MACD",
    explain:
      "Moving Average Convergence Divergence — a momentum gauge built from two moving averages of price. The MACD line is the fast average minus the slow one (default 12 vs 26 days); the signal line is a smoothed version of that (default 9 days); the histogram is the gap between them. When the line crosses above its signal it's a bullish signal (momentum turning up); crossing below is bearish. QT computes it from completed daily bars only — never today's unfinished bar — and leaves it off by default: turn it on to only enter while momentum is bullish, and/or to exit when it turns bearish. Best for swing / daily strategies — it avoids buying into fading momentum. Leave it off for fast intraday trades.",
    url: "https://www.investopedia.com/terms/m/macd.asp",
  },
  macd_fast: {
    term: "MACD fast period",
    explain:
      "The length of the FAST moving average (default 12 days). It reacts to recent price, so lowering it makes the MACD line hug the price more tightly and cross its signal sooner — quicker to spot a turn, but with more false starts (whipsaw). Raising it smooths the line, so it reacts slower and signals later but more reliably. Must stay below the slow period. Rule of thumb: lower = faster & twitchier, higher = slower & steadier.",
    url: "https://www.investopedia.com/terms/m/macd.asp",
  },
  macd_slow: {
    term: "MACD slow period",
    explain:
      "The length of the SLOW moving average (default 26 days) — the main lag knob. A smaller slow period makes the WHOLE MACD faster: crosses fire sooner and you sit out less of a move (less lag), at the cost of more false signals in choppy stretches. A larger slow period makes it slower and laggier, but the crosses it does give are more trustworthy. If MACD feels 'too laggy' (buying in late, selling late), this is the number to lower. Must stay above the fast period.",
    url: "https://www.investopedia.com/terms/m/macd.asp",
  },
  macd_signal: {
    term: "MACD signal period",
    explain:
      "The smoothing applied to the MACD line to make the signal line it crosses (default 9 days). Lowering it makes the signal line track the MACD line more closely, so bullish/bearish crosses trigger sooner — more responsive but twitchier. Raising it delays the crosses, giving fewer, steadier signals with more lag. It fine-tunes how eager the cross itself is, on top of the speed set by the fast/slow periods.",
    url: "https://www.investopedia.com/terms/m/macd.asp",
  },
  vwap: {
    term: "VWAP",
    explain:
      "Volume-Weighted Average Price — today's average price weighted by how much traded at each level. Price above VWAP suggests buyers are in control today.",
    url: "https://www.investopedia.com/terms/v/vwap.asp",
  },
  scanner_replay: {
    term: "Scanner replay",
    explain:
      "Backtests against the market's actual top risers on each past day — the names the live scanner would have surfaced — instead of a fixed symbol list. Risers are reconstructed from a cached year of daily bars, ranked by each day's intraday peak gain (so pump-and-fade names aren't missed). Run a daily sweep in Settings first; add an intraday sweep to replay on 15-minute bars, which lets intraday exits (flatten-before-close, VWAP, entry window) behave for real. Each day only that day's top-N are eligible; your entry rules then decide. The closest a backtest gets to the live 'today's risers' engine.",
    url: "https://www.investopedia.com/terms/b/backtesting.asp",
  },
  replay_top_n: {
    term: "Risers per day (top N)",
    explain:
      "In scanner replay, how many of each past day's biggest movers are eligible to enter that day — top 3, top 10, top 20. The cache stores a wide set (100) of risers per day, so this is a read-time filter: dial it up or down and the backtest re-runs instantly, no re-sweep. Fewer names = only the very strongest movers (more concentrated, more survivorship-flattering); more names = closer to what a broad scanner would surface.",
    url: "https://www.investopedia.com/terms/b/backtesting.asp",
  },
  share_price_band: {
    term: "Share-price band",
    explain:
      "Limit this strategy to symbols within a per-share price range — e.g. set Max to 10 to trade only movers under $10, or a Min to avoid sub-$1 names. It narrows the strategy's universe on top of the scanner's own price floor. 0 on either side means no limit that way.",
    url: "https://www.investopedia.com/terms/s/stock.asp",
  },
  max_day_gain: {
    term: "Max gain today",
    explain:
      "A ceiling on how far a stock can already be up before the bot will buy it. Momentum buys strength, but a stock already up 20%+ is often near exhaustion — buying it means chasing a blow-off top that's prone to reverse. Set e.g. 10 to skip anything already up more than 10% today. 0 turns the ceiling off (no limit).",
    url: "https://www.investopedia.com/terms/b/blowofftop.asp",
  },
  display_timezone: {
    term: "Display timezone",
    explain:
      "Which clock QT writes its times on. Every timestamp is stored in UTC and stays that way — this only changes how those moments are shown, so switching it can never alter a trade, a backtest or a stored record. The default is New York (ET) because that is the clock the US market keeps: 09:30 ET is the open wherever you happen to be sitting. Pick a zone by NAME rather than an offset and daylight saving takes care of itself.",
    url: "https://en.wikipedia.org/wiki/Tz_database",
  },
  regime_filter: {
    term: "Regime filter",
    explain:
      "Only buy stocks while the S&P 500 is above its 200-day moving average — a common definition of a rising market. When it's below, QT stops opening stock positions (exits still work).",
    url: "https://www.investopedia.com/terms/m/movingaverage.asp",
  },
  regime_exit: {
    term: "Sell to cash when the market turns down",
    explain:
      "The exit-side companion to the regime filter (stocks only). When the S&P 500 (SPY) falls below its 200-day moving average — the market's tide going out — this sells the strategy's stock positions so you sit in cash through the downturn, rather than riding the ranked \"least-bad\" names down. It's a blunt, market-wide safety overlay: it fires off SPY, not each stock, so it can pull you out ahead of a name's own stop or MACD signal. Fail-safe: if the regime can't be read (data blip) it does nothing. Note it's a LIVE overlay and, like the entry-side regime filter, isn't reflected in backtests — to see downturn behaviour in a backtest, lean on the MACD-bearish and stop-loss exits, which are.",
    url: "https://www.investopedia.com/terms/m/movingaverage.asp",
  },
  dollar_volume: {
    term: "Dollar volume (on Alpaca's feed)",
    explain:
      "Quantity traded × price. Note: this is only what Alpaca's free feed saw, not the whole market. Stocks use the last completed trading session on IEX (~2–3% of US volume) — a stable full day, since today's bar is only partial while the market is open. Crypto is a rolling 24-hour total from Alpaca's aggregated feed. So a real BTC day is billions, but this column may show only a few thousand — treat it as a liquidity signal to compare like-for-like across symbols, not the true market total.",
    url: "https://www.investopedia.com/terms/v/volume.asp",
  },
  wash_sale: {
    term: "Wash sale",
    explain:
      "Selling a stock at a loss and re-buying it within 30 days disallows the tax deduction for that loss. QT can block or warn. The IRS counts your other accounts too — QT can only see its own trades.",
    url: "https://www.investopedia.com/terms/w/washsalerule.asp",
  },
  leverage: {
    term: "Leverage / margin",
    explain:
      "Trading with borrowed money. Since June 2026, accounts over $2k can trade with up to 4x intraday buying power — meaning losses are also 4x faster, and you can lose more than a position's worth in hours. QT keeps this off unless you unlock it at the server level and confirm the risk.",
    url: "https://www.investopedia.com/terms/m/margin.asp",
  },
  entry_slippage: {
    term: "Entry slippage (marketable buffer)",
    explain:
      "QT never sends a naked market order — it sends a 'marketable' limit priced a little through the market so it crosses the spread and fills. This is how far through, for buys: 0.5% = default. Higher fills more reliably on fast/thin names but at a worse price; 0% is a passive limit at the quote that may not fill. Live/paper only — the backtest models fills with its own spread-cost input.",
    url: "https://www.investopedia.com/terms/s/slippage.asp",
  },
  exit_slippage: {
    term: "Exit slippage + escalating chase",
    explain:
      "How far below the market QT prices the marketable sell limit when exiting (1% = default). If a sell misses the fill (price dropping faster than the order, or a thin book), QT cancels and retries next cycle. Set 'Max exit slippage' above the base to escalate: each miss widens the sell price one step further down, up to the max, so a fast drop still gets out — still a limit, never a market order. Equal base and max = no escalation. Wider = more certain exits, worse price. Live/paper only.",
    url: "https://www.investopedia.com/terms/s/slippage.asp",
  },
  swing_mode: {
    term: "Trading style: Swing vs Intraday",
    explain:
      "A STOCKS-ONLY choice, because it's built on the trading session. Swing holds overnight and judges exits over days: the soft exits (take-profit, VWAP, MACD, RSI, regime) wait until the day after you buy, so intraday noise can't shake you out — stop-loss, trailing stop and your max-holding-time limit still act the same day. Intraday lets those soft exits fire immediately and can flatten before the close, never holding overnight. Stocks default to Swing: spreads and free-data limits punish rapid stock trading, the trade-off being overnight-gap risk. Crypto trades 24/7 with no close, so there's no session to be inside of — this choice doesn't exist for crypto, which uses its exit rules directly plus an optional max holding time.",
    url: "https://www.investopedia.com/terms/s/swingtrading.asp",
  },
  sleeve: {
    term: "Sleeve budget",
    explain:
      "The maximum dollars this one strategy may hold at once. Keeps multiple strategies from fighting over the same cash and caps the damage any single strategy can do.",
    url: "https://www.investopedia.com/terms/a/assetallocation.asp",
  },
  paper_trading: {
    term: "Paper trading",
    explain:
      "Simulated trading with fake money but real market prices, on Alpaca's paper environment. Identical mechanics to live trading with zero financial risk.",
    url: "https://www.investopedia.com/terms/p/papertrade.asp",
  },
  shadow_mode: {
    term: "Shadow mode",
    explain:
      "The engine runs its full decision loop and writes every would-be trade to the journal, but places no orders anywhere — not even simulated ones. The zero-risk first rung of the autonomy ladder.",
    url: "https://en.wikipedia.org/wiki/Shadow_system",
  },
  daily_loss_limit: {
    term: "Daily loss kill switch",
    explain:
      "If today's realized losses reach this limit (in dollars or % of account, whichever is lower), the bot stops opening new positions until tomorrow and alerts you.",
    url: "https://www.investopedia.com/terms/r/riskmanagement.asp",
  },
  bar: {
    term: "Bar (candle)",
    explain:
      "One slice of price history: the open, high, low, close and volume for a period. A '1 hour' bar summarises an hour of trading. Smaller bars = more detail and slower backtests; bigger bars = faster but coarser. Two years of hourly bars for one stock is ~3,500 bars.",
    url: "https://www.investopedia.com/terms/c/candlestick.asp",
  },
  atr: {
    term: "Average True Range (ATR)",
    explain:
      "The average size of a symbol's daily move, as a % of price — gaps between one day's close and the next included, not just the day's high-to-low range. It's the noise floor for your stops: a 2% stop on a stock that routinely swings 4% will shake you out of good trades for no reason. QT can use it two ways (both off by default): an ATR stop places the stop a multiple of ATR below entry, so volatile names get a wider stop and calm ones a tighter stop; ATR sizing sizes each position so a stop-out loses about the same dollars whatever the symbol's volatility.",
    url: "https://www.investopedia.com/terms/a/atr.asp",
  },
  change_30d: {
    term: "30-day change",
    explain:
      "Price change over the last 30 calendar days. Medium-term momentum — slower and less noisy than today's move, and closer to the horizon a swing strategy actually trades on.",
    url: "https://www.investopedia.com/terms/m/momentum.asp",
  },
  sma200: {
    term: "vs 200-day average",
    explain:
      "How far the price sits above (+) or below (−) its 200-day moving average — the same trend test the regime filter applies to the S&P 500, but for this symbol. Above it is generally considered an uptrend; below it, a downtrend.",
    url: "https://www.investopedia.com/terms/m/movingaverage.asp",
  },
  capital_deployed: {
    term: "Capital deployed",
    explain:
      "How much of your account was actually invested, versus sitting in cash. A bot with $200 per trade on a $5,000 account only ever risks 4% — so even a great return on those trades barely moves the account. Judge the strategy by the return on money used; judge your settings by how much you deployed.",
    url: "https://www.investopedia.com/terms/a/assetallocation.asp",
  },
  hold_benchmark: {
    term: "Buy-and-hold benchmark",
    explain:
      "What you'd have made by simply buying the same symbols on day one and doing nothing. If a trading strategy can't beat this, the trading is destroying value — you'd be better off just holding.",
    url: "https://www.investopedia.com/terms/b/buyandhold.asp",
  },
  basket: {
    term: "Basket (curated symbol list)",
    explain:
      "A named group of symbols you pick — a theme like Defense or Banking. It is not an authoritative sector database: Alpaca provides no sector or industry data on this plan, so the starter baskets are hand-picked and yours to edit, and they drift as companies change. A basket is just a convenient, editable list.",
    url: "https://www.investopedia.com/terms/s/sector.asp",
  },
  dca: {
    term: "Dollar-cost averaging",
    explain:
      "Buying a fixed set of symbols on a fixed schedule (e.g. every 7 days) regardless of price or momentum — the same dollars, rain or shine. It removes timing decisions and is the steady baseline a smarter strategy has to beat. QT implements it as independent lots: each scheduled buy is its own separate position (no averaging together, no momentum exits), so they simply accumulate unless you add a stop.",
    url: "https://www.investopedia.com/terms/d/dollarcostaveraging.asp",
  },
  rank_by: {
    term: "Top-N ranking",
    explain:
      "The live engine snapshots the pool, ranks it by the metric you choose, and considers only the top N as buy candidates (your entry rules still apply). Works for a basket (always ranked) and — when you switch ranking on — a watchlist or a custom list. Metrics: today's % move, 30-day return, relative strength (price vs its own 200-day average), or relative strength vs the S&P 500. A backtest can't do this — it tests the whole pool over history because the historical daily ranking can't be reconstructed. Top-N is a live feature only.",
    url: "https://www.investopedia.com/terms/r/relativestrength.asp",
  },
  rank_enabled: {
    term: "Rank & take top N",
    explain:
      "For a watchlist or a custom list, turn this on to trade only the strongest few names instead of the whole list: each cycle the engine ranks the pool by your chosen metric and keeps the top N as candidates (your entry rules still decide from there). Off = consider the whole list, entry rules alone deciding. Baskets are always ranked, so this is implicit there. It's a live feature — a backtest can't reconstruct the historical daily ranking, so it tests the whole pool. Pair it with 'rotate out when it leaves the top N' to rotate into and out of names as their strengths change.",
    url: "https://www.investopedia.com/terms/r/relativestrength.asp",
  },
  rs_vs_spy: {
    term: "Relative strength vs the market",
    explain:
      "Ranks each basket member by how much it has out-performed the S&P 500 (SPY) over a ~90-day window — the member's return minus SPY's return over the same span. This is the classic sector-rotation 'relative strength', and it differs from 'Relative strength (vs 200-day average)': a name can sit above its own 200-day trend yet still lag the market. Positive = beating SPY; negative = trailing it. Stocks only (SPY is a stock benchmark). Like all top-N ranking it's a live feature — a backtest can't reconstruct the historical daily basket ranking.",
    url: "https://www.investopedia.com/terms/r/relativestrength.asp",
  },
  rotate_on_rank_dropout: {
    term: "Rotate on rank drop-out",
    explain:
      "For a ranked strategy (a basket, or a watchlist/custom list with 'Rank & take top N' on), sell a holding the moment it falls out of the current top-N ranking — the essence of a rotation strategy: always hold the strongest few, rotating into new leaders as the ranking shifts. It's a live feature (the engine re-ranks each cycle); a backtest can't reconstruct the historical daily ranking. Pair it with a wide stop-loss as a safety net and the rotation does the rest.",
    url: "https://www.investopedia.com/terms/s/sectorrotation.asp",
  },
  trade_rate: {
    term: "Trade-rate limit",
    explain:
      "A self-imposed cap on how many new positions the bot may open per day, across all strategies. Overtrading — trading too often, paying the spread each time — is one of the most reliable ways retail traders lose.",
    url: "https://www.investopedia.com/terms/o/overtrading.asp",
  },
  day_change: {
    term: "Today / Day (% change)",
    explain:
      "How much the symbol has moved — but measured from a DIFFERENT starting point depending on what it is, because the two markets do not have the same shape. A stock is measured from the previous session's CLOSE, so the number resets at 09:30 ET and holds still overnight. Crypto never closes, so there is no previous close to measure from; it is a ROLLING 24-HOUR change instead, always comparing against the price at this same moment yesterday, and it keeps moving all night. That means a stock at +3% and a coin at +3% are not the same claim, and the entry rule that reads this column (Min gain today) inherits the same split. It is one label over two measurements on purpose — there is no third definition that is honest for both.",
    url: "https://www.investopedia.com/terms/c/closingprice.asp",
  },
  min_day_gain: {
    term: "Min gain today (%)",
    explain:
      "The stock must be up at least this much today before it can be bought — the classic momentum filter. 0 switches it off, so the day's direction stops mattering at all, which is what a buy-the-dip entry (like the RSI crossing) needs: a stock that has just stopped falling is usually still red. You can also set a NEGATIVE value, which is a real limit rather than off — '-5' means 'it may be down today, but no worse than 5%'.",
    url: "https://www.investopedia.com/terms/m/momentum.asp",
  },
  entry_window: {
    term: "Entry window (ET)",
    explain:
      "Restricts buying only, on purpose, and only within regular US market hours. New positions are only opened between these US-Eastern times; outside the window entries are skipped. Selling is never narrowed by this window — exits, trailing stops and stop-losses fire whenever they're triggered during market hours, because you must always be able to get out (a window that could block a stop-out would be dangerous). That's why it's an 'entry' window, not a 'trading' window. Note for stocks: QT trades the regular session only, so neither buys nor sells happen in pre-/after-hours anyway — this window just narrows the open further (e.g. skip the chaotic first minutes after 09:30, or stop opening late in the day). Crypto trades 24/7, so ET hours mean little there — usually leave this off for crypto.",
    url: "https://www.investopedia.com/terms/t/tradinghours.asp",
  },
  max_holding: {
    term: "Max holding time (hours)",
    explain:
      "Force an exit once a position has been held this many hours, whatever the price — a time stop. Caps how long capital sits in one trade and bounds overnight/weekend exposure. 0 = off (hold until another exit rule fires). It's a HARD limit: like the stops, it fires even on the day you bought, and even in swing mode. For crypto this is the main way to keep trades short, since there's no market close to flatten against. One honest caveat: it can only fire while QT is actually running — if the container is down overnight, nothing sells.",
    url: "https://www.investopedia.com/terms/h/holdingperiod.asp",
  },
  sizing: {
    term: "$ per trade",
    explain:
      "Dollars committed to each new position. For stocks it's rounded down to whole shares, so the real amount is a little less (unless market + fractional trading is on). Bigger = fewer positions fit the sleeve and each trade moves the account more; smaller = more diversification but small wins barely register. Must be ≤ the sleeve budget.",
    url: "https://www.investopedia.com/terms/p/positionsizing.asp",
  },
  market_fractional: {
    term: "Market orders + fractional shares",
    explain:
      "Two things at once, and which of them matters depends on the asset. FOR STOCKS: off by default, the strategy sends price-protected marketable limit orders and buys whole shares, so a small $ per trade can't buy an expensive name at all ($100 buys 0 whole shares of a $400 stock and the buy is skipped). Turn it on and it sends plain market orders sized by dollar amount, so that $100 buys about a quarter of a share and fills immediately. FOR CRYPTO: the fractional half does nothing — crypto is always bought in fractions either way — so all this changes is the order type. The trade-off is the same for both: a market order takes whatever price is there, with no limit protecting you on a fast or thin move, while a limit order protects the price but can sit unfilled. Best on liquid names you'd otherwise miss; leave it off for thin small-caps where the spread can bite.",
    url: "https://www.investopedia.com/terms/f/fractionalshare.asp",
  },
  max_positions: {
    term: "Max positions",
    explain:
      "The most positions open at once. On a strategy this caps that strategy; the account-wide rail in Settings caps everything across strategies — the binding limit is whichever is smaller, and sleeve ÷ $-per-trade can cap it lower still. More = more diversification but more simultaneous risk.",
    url: "https://www.investopedia.com/terms/d/diversification.asp",
  },
  max_exposure: {
    term: "Max total exposure ($)",
    explain:
      "A hard ceiling on the total dollars invested across all open positions at once. QT also never lets total exposure exceed your account's cash (the no-leverage rail), so this only tightens things further. Lower = more cash held in reserve, smaller drawdowns.",
    url: "https://www.investopedia.com/terms/m/marketexposure.asp",
  },
  cooldown: {
    term: "Cooldown after a loss (hours)",
    explain:
      "After a losing exit in a symbol, don't re-buy that same symbol for this many hours. Stops the bot from immediately piling back into a name that just stopped it out and churning spread on a falling knife. 0 = no cooldown.",
    url: "https://www.investopedia.com/terms/t/trading-psychology.asp",
  },
  universe: {
    term: "Universe",
    explain:
      "Where a strategy's buy candidates come from: Scanner (today's risers), a Basket (your curated list, ranked top-N), Watchlist (your pinned symbols), or a Custom fixed list. The strategy's entry rules and the safety rails then decide what actually trades from that pool. A strategy trades one asset class, so its universe is scoped to that class — a stocks strategy never sees crypto, and vice-versa.",
    url: "https://www.investopedia.com/terms/s/stockscreener.asp",
  },
  custom_symbols: {
    term: "Specific symbols",
    explain:
      "The engine considers exactly the symbols you list each cycle — your entry and exit rules still apply. Good for a focused, one-off strategy (e.g. just SPCX) without building a whole basket. Only the current asset class is searchable here, because a strategy trades one asset class.",
    url: "https://www.investopedia.com/terms/s/stock.asp",
  },
  atr_stop: {
    term: "ATR stop (× ATR)",
    explain:
      "Sets the stop at a multiple of this symbol's Average True Range — its typical daily move — instead of a fixed %. A volatile stock gets a wider stop, a calm one a tighter stop, so ordinary daily wiggle doesn't shake you out. It's recomputed each bar, so it breathes with the symbol's volatility. While it is on it OVERRIDES the fixed stop-loss (which stays as the fallback if ATR can't be computed). This is the HARD stop only — the trailing stop has its own separate ATR setting. 0 = off.",
    url: "https://www.investopedia.com/terms/a/atr.asp",
  },
  exit_giveback: {
    term: "Give back at most (% of the gain)",
    explain:
      "Sells once the position has handed back this share of its BEST gain — not this share of its price. That distinction is the whole point. A 13% trailing stop on a position that only ever rose 7% cannot protect anything: its level sits below what you paid, so the only thing it can do is book a loss. A give-back of 25% instead means a stock that peaked +170% sells at +127%, and one that peaked +5% sells at +3.75%. The tolerance grows with the move, so it sits far away during a big run and close during a small one — and it can never turn a winner into a loser, because the exit price is always above your entry. Unlike a take-profit it sets NO ceiling: the position can run as far as it likes so long as it keeps making new highs. Use one or the other, not both — a take-profit caps the upside, this bounds the give-back. 0 = off.",
    url: "https://www.investopedia.com/terms/t/trailingstop.asp",
  },
  rsi_cross_above: {
    term: "Buy as RSI crosses up through",
    explain:
      "Buys only in the window where RSI has just risen THROUGH this level — below it a few days ago, above it now. That is a different question from the Min/Max RSI band above: a band lets in a stock sitting at 32 and doing nothing for six weeks, while a crossing only lets it in at the moment selling pressure broke. 30 is the classic level (coming up out of 'oversold'). Set to 0 to switch it off. Note this pairs badly with 'require MACD bullish' — a stock that has just turned up usually does not have a bullish daily MACD yet, because MACD lags, so switching both on can mean almost nothing ever qualifies.",
    url: "https://www.investopedia.com/terms/r/rsi.asp",
  },
  rsi_exit_below: {
    term: "Sell if RSI drops below",
    explain:
      "Sells when RSI falls through this floor — the mirror of the overbought exit above. Where 'sell if RSI above' takes profit on froth, this one gets you out when momentum has genuinely gone rather than merely paused. 0 = off.",
    url: "https://www.investopedia.com/terms/r/rsi.asp",
  },
  rsi_falling: {
    term: "Exit when RSI turns down",
    explain:
      "Sells as soon as RSI is lower than it was three days ago, wherever it happens to sit. This catches the roll-over early: an RSI of 61 that was 68 three days ago is still a perfectly healthy-looking number, and is exactly the point at which a move has stopped working. Use it instead of a fixed level if you would rather leave on the turn than wait for a threshold.",
    url: "https://www.investopedia.com/terms/r/rsi.asp",
  },
  macd_strength: {
    term: "Rank by MACD strength",
    explain:
      "Ranks your list by how far the MACD line has pulled ahead of its signal line, measured as a percentage of the share price. Higher = stronger current up-momentum. The percentage matters: raw MACD grows with the share price, so a $400 stock always shows a bigger number than a $14 one no matter which is actually moving — dividing by price is what makes two different stocks comparable. Be aware this is a LEVEL, and the MACD gap is widest late in a move, so it tends to rank names that have already run.",
    url: "https://www.investopedia.com/terms/m/macd.asp",
  },
  macd_slope: {
    term: "Rank by MACD momentum building",
    explain:
      "Ranks by how fast the MACD gap is GROWING over the last 3 days, rather than how big it is. This is the early version: a stock whose momentum is accelerating ranks above one whose MACD is already high but flattening off. If you have been buying things that top out shortly after you buy them, this is the setting to try — ranking by any 'how far has it gone' measure (RSI, MACD strength, 30-day return) puts the most-extended names at the top of your list by design.",
    url: "https://www.investopedia.com/terms/m/macd.asp",
  },
  atr_trail: {
    term: "ATR trailing stop (× ATR)",
    explain:
      "Trails the stop a multiple of this symbol's Average True Range — its typical daily move — below the highest price your position has seen, instead of a fixed %. This is the setting that decides how long a winner is allowed to run, and it is the one a mixed list breaks hardest: a 3% trail is inside a single ordinary day for a volatile stock (so it sells on noise) and never triggers at all for a steady one. Scaling it by ATR gives each symbol a trail sized to its own behaviour. While it is on it OVERRIDES the fixed trailing stop, which stays as the fallback if ATR can't be computed. Independent of the ATR hard stop — you can use either, both, or neither. 0 = off.",
    url: "https://www.investopedia.com/terms/a/atr.asp",
  },
  atr_risk: {
    term: "Risk $ per trade (ATR sizing)",
    explain:
      "Sizes each position so a stop-out loses about this many dollars, no matter how volatile the stock is — a wild stock gets a smaller position, a calm one a larger position, for the same risk. Needs the ATR stop turned on. 0 = off (use the fixed $ per trade).",
    url: "https://www.investopedia.com/terms/p/positionsizing.asp",
  },
  atr_period: {
    term: "ATR period (days)",
    explain:
      "How many completed daily bars the Average True Range averages over. 14 is standard. Computed from completed daily bars only — never today's in-progress bar — so it's look-ahead-safe, and the stop is recomputed each bar, breathing with the symbol's volatility.",
    url: "https://www.investopedia.com/terms/a/atr.asp",
  },
  order_fills: {
    term: "Order fills (slippage)",
    explain:
      "How aggressively QT prices its marketable limit orders. Defaults match the built-in behaviour; widen them if exits or entries miss fills on fast, thin movers. These affect live/paper orders only — the backtest uses its own spread-cost setting and assumes fills.",
    url: "https://www.investopedia.com/terms/s/slippage.asp",
  },
  starting_cash: {
    term: "Starting cash ($)",
    explain:
      "The simulated account the backtest begins with. It defaults to the selected strategy's sleeve (the most that one strategy is ever allowed to deploy) — a single-strategy backtest can never put more than its sleeve to work, so a bigger account would just sit idle and dilute the account-% return. Give it room: several times your $-per-trade, or the account can't hold multiple positions and one early loss can lock it out of further trades. When unsure, read 'return on money used', not account %.",
    url: "https://www.investopedia.com/terms/b/backtesting.asp",
  },
  spread_cost: {
    term: "Spread cost per side (%)",
    explain:
      "Models the bid-ask spread you pay on entry and exit — subtracted from every fill, each side. Thin small-caps have wide spreads, so set this honestly (0.2–0.5%+); too low flatters the result. It does not model missed fills, gaps, or slippage beyond the spread — real fills can be worse.",
    url: "https://www.investopedia.com/terms/b/bid-askspread.asp",
  },
  history_days: {
    term: "History (days)",
    explain:
      "How far back the backtest replays. Longer covers more trades and market conditions (more reliable) but needs more cached data. A backtest is path-dependent, so the same strategy can show different trades over 50 vs 100 days — judge by per-trade stats across windows, not a single window's total return.",
    url: "https://www.investopedia.com/terms/b/backtesting.asp",
  },
  scanner_price: {
    term: "Price floor / cap",
    explain:
      "Only scan symbols in this per-share price range. The $ floor keeps illiquid penny/OTC pumps (hard to exit) off the list; a cap (0 = none) lets you focus on cheaper movers. Applied before ranking, so it shapes the whole shortlist.",
    url: "https://www.investopedia.com/terms/p/pennystock.asp",
  },
  scanner_rows: {
    term: "Rows per list",
    explain:
      "How many top movers to show per market (stocks and crypto each). It's also the count the live engine considers as candidates when a strategy's universe is the scanner. More = a longer shortlist that reaches weaker movers.",
    url: "https://www.investopedia.com/terms/r/relativestrength.asp",
  },
  scanner_exclude: {
    term: "Never trade these",
    explain:
      "Symbols the scanner always drops and the engine never buys, in both markets. Use it to permanently avoid names you don't want the bot touching — e.g. a stock you already hold elsewhere, or one that keeps whipsawing you.",
    url: "https://www.investopedia.com/terms/s/stockscreener.asp",
  },
  overfitting: {
    term: "Overfitting",
    explain:
      "Tuning a strategy's settings so tightly to past prices that it fits the noise, not the signal — it looks brilliant on the history you tested and falls apart on anything new. The classic trap of any parameter search. The defences: judge a config on data it never saw (out-of-sample), prefer settings whose neighbours also do well (a plateau, not a lone spike), and count how many combinations you tried — one winner out of thousands is often just luck.",
    url: "https://www.investopedia.com/terms/o/overfitting.asp",
  },
  parameter_search: {
    term: "Parameter search",
    explain:
      "Systematically trying many settings for a strategy (min gain, stops, take-profit) through the same backtester, instead of guessing one by hand — this is a search, not 'AI'. QT searches on the first ~70% of the history and reports the result on the final ~30% it never optimized on, so a lucky in-sample fit gets caught. The output is a hypothesis: an editable draft strategy, born disabled, that still has to prove itself in shadow then paper. It never enables anything for you.",
    url: "https://www.investopedia.com/terms/b/backtesting.asp",
  },

  // ---- Symbol-detail chart overlays (display-only) ----
  chart_markers: {
    term: "Buy / sell markers",
    explain:
      "The green ▲ (buys) and red ▼ (sells) come from this symbol's trade journal, placed on the day each trade happened — hover for the price, reason and P&L. They let you see where the strategy actually entered and exited against the price action: did it buy strength and sell into weakness, or the other way around? Nothing to interpret numerically — they're a record of what the bot did here.",
    url: "https://www.investopedia.com/terms/t/trade.asp",
  },
  ma_overlay: {
    term: "50 & 200-day moving averages",
    explain:
      "The average closing price over the last 50 days (gold) and 200 days (cyan), redrawn each day. They smooth out the noise to show the trend: price above a rising average is an uptrend, below a falling one is a downtrend. Traders watch the cross — the 50-day rising above the 200-day is the bullish 'golden cross', dropping below is the bearish 'death cross'. The 200-day is the slow, big-picture line; the 50-day turns sooner.",
    url: "https://www.investopedia.com/terms/m/movingaverage.asp",
  },
  ema_overlay: {
    term: "EMA 9 & 21",
    explain:
      "Exponential moving averages that weight recent prices more, so they react faster than the 50/200-day lines — this is short-term trend and momentum. Price above a rising 9 and 21 EMA, with the 9 above the 21, is short-term bullish; the 9 crossing below the 21 is an early warning that momentum is fading. Use them for timing within a trend, not the big-picture direction.",
    url: "https://www.investopedia.com/terms/e/ema.asp",
  },
  bollinger_overlay: {
    term: "Bollinger Bands",
    explain:
      "A 20-day average with an upper and lower band set 2 standard deviations away, so the bands widen when volatility rises and pinch in when it falls. Price riding the upper band = stretched/strong; hugging the lower band = weak or oversold; a 'squeeze' (very narrow bands) often comes before a big move. It frames how far price has stretched from normal — not a buy/sell signal on its own.",
    url: "https://www.investopedia.com/terms/b/bollingerbands.asp",
  },
  atr_stop_line: {
    term: "ATR-stop level",
    explain:
      "An illustrative trailing stop drawn at close − 2×ATR (ATR = the symbol's typical daily move). It shows how far a volatility-based stop would sit below price and how it 'breathes' — wider when the stock is volatile, tighter when calm — so ordinary wiggle doesn't shake you out. It is not a specific position's live stop, just a visual for where a sensible stop might ride.",
    url: "https://www.investopedia.com/terms/a/atr.asp",
  },
  volume_overlay: {
    term: "Volume",
    explain:
      "Shares (or contracts) traded each day — green when the day closed up, red when down. It's the conviction behind a move: a breakout on high volume is far more trustworthy than one on light volume, and a rally on fading volume is suspect. Note for stocks: the free IEX feed sees only a slice of true volume, so read it for relative comparison (this bar vs recent bars), not absolute size.",
    url: "https://www.investopedia.com/terms/v/volume.asp",
  },
  rsi: {
    term: "RSI (Relative Strength Index)",
    explain:
      "A 0–100 momentum oscillator over 14 days. Above 70 = overbought (stretched, prone to pull back); below 30 = oversold; the 50 line is the momentum midline — above 50 is bullish, below is bearish. The shaded 50–70 band (green) is the sweet spot: healthy uptrend momentum that isn't yet overbought. Above 70 momentum is strong but chasing it is risky; that's why 'good' here is the band, not simply 'as high as possible'.",
    url: "https://www.investopedia.com/terms/r/rsi.asp",
  },
  rsi_entry: {
    term: "RSI entry band",
    explain:
      "Only buy when the symbol's 14-day RSI sits inside this band (0 on a bound = that side is off). Max RSI is the useful one for chasing risers: set it to, say, 70 to skip names that are already overbought and prone to pull back, so you enter strength that still has room rather than buying the top. Min RSI sets a floor if you only want names with real momentum behind them. RSI is measured on completed daily closes, so it's a swing-timeframe filter, not an intraday one.",
    url: "https://www.investopedia.com/terms/r/rsi.asp",
  },
  rsi_exit: {
    term: "Sell when RSI is overbought",
    explain:
      "Sell the position once its 14-day RSI rises to or above this level (0 = off). It's a take-profit on froth: an RSI of 70–80+ means the move is stretched and often about to cool, so this books the gain into strength instead of waiting for a stop. Pairs naturally with ranking a basket by RSI (you rotate into the strongest names, then step out as each gets overextended). Like the entry band it's computed on completed daily closes, so it fires at most once per day, not on every intraday wiggle.",
    url: "https://www.investopedia.com/terms/r/rsi.asp",
  },
  rs_ratio: {
    term: "Relative strength vs SPY",
    explain:
      "This symbol's price divided by the S&P 500's (SPY), rebased to 1.0 at the start of the window. Above 1.0 (shaded green) means it has out-performed the market since then; a rising line means it's leading right now. Below 1.0 or falling means it's lagging. It answers 'is this a leader or a laggard?' independent of whether the whole market went up or down — the good zone is above 1.0 and rising.",
    url: "https://www.investopedia.com/terms/r/relativestrength.asp",
  },
};
