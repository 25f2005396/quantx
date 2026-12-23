# QuantX

A quantitative research, simulation and paper-trading platform for Indian equities. It has a C++20 matching engine, a cost-aware backtester with overfitting controls, an options library, a rule-based investment committee, and a dashboard.

**Status:** research and paper trading work today on real daily NSE data. There is no broker adapter, so QuantX cannot place a live order. See the [roadmap](docs/ROADMAP.md) for what is not built yet, the [audit](audit/REPORT.md) of 24 December 2026, and the [corrections](audit/CORRECTIONS.md) that followed.

## Main result so far

Five strategies, each tested on the NIFTY 200 and the NIFTY 50. **None passes validation on either.** Out of sample from January 2021 to December 2026, after costs:

| NIFTY 200 | CAGR | Sharpe | Active t | Deflated Sharpe | Overfitting | Alpha (t) | Verdict |
|---|---|---|---|---|---|---|---|
| Momentum | 25.7% | 0.86 | 1.61 | 0.13 | 0.95 | +5.4% (1.1) | Unproven |
| Low volatility | 12.9% | 0.62 | −1.20 | 0.00 | 0.81 | +0.0% (0.0) | Unproven |
| Breakout | 11.9% | 0.46 | −2.17 | 0.00 | 0.07 | −3.4% (−1.9) | Loses to benchmark |
| Reversal | 5.3% | 0.07 | −2.28 | 0.00 | 0.15 | −9.7% (−2.3) | Loses to benchmark |
| Pairs (against cash) | 4.3% | −0.49 | −1.28 | 0.00 | 0.87 | −1.5% (−1.5) | Unproven |
| *Equal-weight universe* | *16.9%* | *0.73* | | | | | |
| *NIFTY 200 price index* | *11.6%* | *0.45* | | | | | |

| NIFTY 50 | CAGR | Sharpe | Active t | Deflated Sharpe | Overfitting | Alpha (t) | Verdict |
|---|---|---|---|---|---|---|---|
| Low volatility | 11.6% | 0.50 | −1.24 | 0.00 | 0.81 | −1.3% (−0.4) | Unproven |
| Momentum | 9.7% | 0.31 | −1.66 | 0.00 | 0.31 | −5.5% (−1.8) | Unproven |
| Pairs (against cash) | 6.6% | 0.36 | 0.98 | 0.03 | 0.01 | +0.8% (0.9) | Unproven |
| Breakout | 4.4% | −0.03 | −3.73 | 0.00 | 0.19 | −8.3% (−3.4) | Loses to benchmark |
| Reversal | 2.8% | −0.13 | −3.61 | 0.00 | 0.29 | −10.0% (−3.3) | Loses to benchmark |
| *Equal-weight universe* | *15.7%* | *0.72* | | | | | |
| *NIFTY 50 price index* | *10.0%* | *0.35* | | | | | |

"Unproven" means the data cannot tell the strategy from its benchmark. "Loses to benchmark" means the whole 95% interval for its active return is below zero. Alpha is the yearly return left after removing market exposure.

**Momentum on the NIFTY 200 is the one lead, and it is not proven.** It beat the basket by about 9 points a year, but over a third of that was extra market risk (beta 1.3), it had a 35% drawdown, and the gain came from 2021 to 2024: it trailed the basket by 18 points in 2025 and 2 points in 2026. With 66 configurations tried, a result this good is not distinguishable from luck, and the best-looking settings on past data did not stay best. The same rule trailed the basket on the NIFTY 50.

### What survivorship bias was worth

Each date uses the index as it stood then, including companies later dropped, merged or bankrupt. Holding today's members throughout would have added:

| Out-of-sample CAGR, equal-weight basket | Today's list | List at the time | Bias |
|---|---|---|---|
| NIFTY 50 | 21.6% | 15.7% | 5.9 points |
| NIFTY 200 | 26.5% | 16.9% | 9.5 points |

The wider index is more flattered by hindsight because more of its members come and go: 348 securities passed through it in ten years.

### How the data was checked

- **Membership.** The NIFTY 200 history was read from NSE's press releases and equals NSE's own constituent file on all 11 dates obtained, from November 2017 to December 2026. No file was found between February 2019 and August 2023; for that stretch the evidence is that every recorded change is consistent, the count is always 200 companies, and the NIFTY 50 is always a subset. The NIFTY 50 history equals NSE's file on 21 dates.
- **Prices.** Every vendor price is compared with NSE's official daily files. That found and fixed 336 bad or missing bars and partial adjustments, 244 of them on one session (2025-03-18) that the vendor had recorded as the previous day's close, plus a session on 2026-01-15 when the exchange was shut. Twenty delisted companies are priced from NSE's files. Seven demergers and bonuses are adjusted by hand in `data.py`.

## Run it

You need Python 3.12 or later and a C++20 compiler (on Windows, `g++` from MSYS2 UCRT64). In PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m quantx build      # compile the engine, run its tests and benchmark
.\.venv\Scripts\python.exe -m quantx fetch      # ten years of daily bars; the first run also downloads about 130 MB from NSE; later ones take about a minute
.\.venv\Scripts\python.exe -m quantx research   # every strategy on both universes, about a minute
.\.venv\Scripts\python.exe -m quantx paper --reset 250 --steps 250   # replay the paper desk; add --universe nifty50 for the other account
.\.venv\Scripts\python.exe -m quantx serve      # http://localhost:8000
.\.venv\Scripts\python.exe -m pytest
```

## How it fits together

| Path | Role |
|---|---|
| `engine/` | Order book: array price ladder, intrusive queues, three-level bitmap, lock-free SPSC ring. C ABI for Python. |
| `quantx/universe.py`, `nifty200.json`, `nse_archive.py` | Point-in-time membership of both indices; NSE's official prices, used for delisted stocks and to correct the vendor |
| `quantx/data.py` | Download, provenance hashes, repair of vendor errors, aligned panel |
| `quantx/costs.py` | STT, stamp duty, exchange, SEBI, GST and DP charges, spread and square-root impact |
| `quantx/backtest.py` | Event-driven simulator: decide at the close, trade from the next open, partial fills |
| `quantx/strategies.py`, `validation.py`, `research.py` | Strategies, statistical tests, and the protocol that joins them |
| `quantx/options.py` | Black-Scholes, binomial, Monte Carlo, Heston, implied volatility, multi-leg positions |
| `quantx/risk.py` | VaR, expected shortfall, Kupiec test, covariance shrinkage, risk parity, stress replay |
| `quantx/scanner.py`, `agents.py` | Setups scored on their own measured history; committee with risk veto |
| `quantx/paper.py` | Paper desk with stops, loss limits, kill switch and hash-chained audit log |
| `quantx/api.py`, `web/` | FastAPI service and a dashboard with no build step |

## Validation protocol

1. Backtest every parameter combination after costs. All 66, across both universes, count as trials.
2. Choose parameters on the trailing three years, trade them for the next six months, and roll forward.
3. Stitch those windows and simulate them once, so changing parameters pays its own costs.
4. Accept only if the active return has a Newey-West t-statistic of at least 2, the deflated Sharpe probability is at least 0.95, the probability of backtest overfitting is at most 0.20, and the active return survives doubled costs.

Rejected strategies are then labelled "loses to benchmark" or "unproven", and beta and alpha are reported beside the active return.

Tests delete the future and check that no past signal, score or target changes.

## Known limitations

- **Six years out of sample.** A genuinely good strategy (information ratio 0.5) would pass the t-test only about 22% of the time. These years have also been studied before; only sessions after 2026-12-22 are untouched.
- **Small parameter effect.** A 15% cap per stock leaves the five-stock settings of momentum and reversal on the NIFTY 50 only 75% invested. It is kept, because changing it after seeing results would be hindsight.
- **Cash** earns India's 3-month rate for the previous month (OECD), a stand-in for Treasury bills.
- **Delisted companies** are priced from NSE's archive without dividends, about 1% a year on those stocks.
- **Pairs on the NIFTY 200** assumes every stock can be shorted through futures, and many mid-caps have none. About 1,800 pairs are tested each time, so many pass by chance.
- **The paper desk currently holds only cash.** It trades a setup only if replaying the desk's own trade (next open, stop or 20 sessions, after costs) has beaten both cash and the average stock with a t-statistic of at least 3.2. That bar was set from simulated noise, so that any of four worthless setups has a 5% chance of ever passing in 20 years of daily re-testing. The highest any setup has reached is 1.3. The price of caution is missing market rises: over 1,000 sessions cash earned 29% while the basket, before costs, gained 78%.
- **The bar is high, so real but modest edges will be missed.** With ten years of data, a setup whose true edge is 3 standard errors would pass less than half the time.
- **Membership is updated by hand.** `fetch` stops with instructions when NSE's list no longer matches the recorded history.
- **The matching engine has no self-trade prevention**, because orders do not carry a participant. Its benchmark, a median of 23 million operations a second on the development machine (17.8 to 25.3 across nine runs), covers the matching core only: one thread, no network, risk checks or persistence. Through Python it is under one million.
- **Data source.** Yahoo Finance is unofficial and delayed. Differences from NSE below 1% are not corrected, and a few of 2-4% around rights issues remain.
- **Daily bars.** Spread and impact are modelled, not observed. The assumed half-spread is 2 basis points for liquid stocks and widens as traded value falls. If a day touches a stop, the fill assumes the stop price or the open, whichever is worse.
- **Costs.** 2026 rates apply to all history. Capital gains tax is excluded.
- **Pairs.** Short legs use spot prices as a stand-in for futures.
- **The scanner's setups were chosen with knowledge of the period**, so their measured edge is optimistic.
- **Agents are rules, not language models.** That makes decisions reproducible. They do not read news or filings.

This is research software, not investment advice.
