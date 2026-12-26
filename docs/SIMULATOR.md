# The strategy simulator

The Strategy simulator page (Research menu) replays a strategy through past prices, order by order, with pretend money. Prices are real; orders, trades and profits are simulated. Nothing is sent to a broker, and no code here can do so.

The code is [simulator.py](../quantx/simulator.py) and [measure.py](../quantx/sim/measure.py), on top of the event-driven engine in [quantx/sim](../quantx/sim). The standard backtester is unchanged and still produces every published result. A simulation never changes a verdict: those come only from the [independent tests](EVIDENCE.md), and none of the strategies has passed them.

## Which decisions are replayed

- **Settings chosen as it went** (the default) uses the settings the published walk-forward research picked every six months from earlier data only. It starts on the evening before the first trading day of that test, 22 January 2021.
- **A fixed setting** is allowed for study. If it is picked because it did well, its result is hindsight.
- **Sessions after 24 December 2026 are refused.** They are reserved for the final test described in [EVIDENCE.md](EVIDENCE.md).
- Pairs run on real futures contracts by default, because shares cannot be sold short overnight in the cash market. Running them on share prices is a what-if and is labelled so.

## What a run does

1. The strategy's wishes are worked out from data up to each evening. The run cannot see later rows.
2. The standard backtester runs those wishes.
3. The event-driven engine runs them under the same assumptions. The two must agree to within Rs 1 at every close, with the same number of trades. If they do not, the page says the comparison cannot be trusted.
4. Assumptions are changed one at a time until they are the ones asked for: NSE's own prices with splits and payouts, dated charges, the day's volume and price steps, and then any changes to volume share, fees, slippage, order life, delay and risk limits. Each step's effect on the yearly return is shown. The effects depend on the order of the steps.
5. The final run is repeated without any costs, to show what costs took.

The risk limits are those of the practice account. They are not worked out for futures, so that combination is refused.

## Definitions

| Figure | Meaning |
|---|---|
| All shares equally | Buys every share the strategy could choose from on the run's first day, evens them out monthly and pays costs. Published research has the same basket already invested before the test, so its figure differs slightly (17.0% a year against 16.7% for the NIFTY 200) |
| Trade | From the first purchase (or short sale) of a share until nothing is left, after fees and including payouts. Slippage is already in the prices |
| Profit factor | Gains of winning trades divided by losses of losing trades |
| Turnover | Value bought and sold in a year divided by the average account |
| Exposure | Value of all positions, long and short, divided by the account |
| Money tied up | The part of the account that was not free cash. For futures this is margin |
| Costs | The yearly return without costs less the return with them. Called material above 1 point a year |
| Market conditions | Decided from what was known the evening before. They overlap. Under 60 sessions no figure is given |
| Where the return came from | Interest on cash, moving with the market, choice of shares before costs, and costs. Simple yearly averages that add up exactly |

## The record

Every request is written to `data/sims.db` before it starts, then its result, failure or stop. Rows can only be added, and each carries a fingerprint of the one before, so a changed row is noticed. Each holds the time, all settings, the fingerprint of the prices and of the strategy and simulator code. Asking for the same run on the same prices and code opens the earlier result. Orders and trades are in `data/sims/`, one file a run. These files are not downloaded again after a loss, so back them up with the rest of `data/`.

One simulation runs at a time, on four processes. The page can stop it. Data updates wait for it, and it waits for them.

## Checks, 26 December 2026

- All ten strategy and list combinations were run on real data. Standard results equal the published ones, event-driven results equal those of [EVIDENCE.md](EVIDENCE.md), and profit by share and the other lines add up to the account's change.
- Costs took over 1 point a year from eight of the ten. They turned a lead over the basket into a shortfall for one: NIFTY 200 reversal lost 16.1 points a year to them.
- `tests/test_simulator.py` checks trades, splits, payouts and fees against hand-worked cases, that later prices change nothing, that every choice reaches the engine, and that the record cannot be altered unnoticed.

## Limits

- Daily prices only. The order of moves within a day is not known.
- Slippage is an estimate from volatility and volume, not a measured order book.
- The more settings are tried, the more likely one looks good by luck. The page counts the different runs for this reason.
- A past result is not a forecast.
