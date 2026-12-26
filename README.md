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
| *NIFTY 200 price index* | *11.5%* | *0.45* | | | | | |

| NIFTY 50 | CAGR | Sharpe | Active t | Deflated Sharpe | Overfitting | Alpha (t) | Verdict |
|---|---|---|---|---|---|---|---|
| Low volatility | 11.6% | 0.50 | −1.24 | 0.00 | 0.81 | −1.3% (−0.4) | Unproven |
| Momentum | 9.7% | 0.31 | −1.66 | 0.00 | 0.31 | −5.5% (−1.8) | Unproven |
| Pairs (against cash) | 6.6% | 0.36 | 0.98 | 0.03 | 0.01 | +0.8% (0.9) | Unproven |
| Breakout | 4.4% | −0.03 | −3.73 | 0.00 | 0.19 | −8.3% (−3.4) | Loses to benchmark |
| Reversal | 2.8% | −0.13 | −3.61 | 0.00 | 0.29 | −10.0% (−3.3) | Loses to benchmark |
| *Equal-weight universe* | *15.7%* | *0.72* | | | | | |
| *NIFTY 50 price index* | *9.9%* | *0.35* | | | | | |

"Unproven" means the data cannot tell the strategy from its benchmark. "Loses to benchmark" means the whole 95% interval for its active return is below zero. Alpha is the yearly return left after removing market exposure.

**Momentum on the NIFTY 200 is the one lead, and it is not proven.** It beat the basket by about 9 points a year, but over a third of that was extra market risk (beta 1.3), it had a 35% drawdown, and the gain came from 2021 to 2024: it trailed the basket by 18 points in 2025 and 2 points in 2026. With 66 configurations tried, a result this good is not distinguishable from luck, and the best-looking settings on past data did not stay best. The same rule trailed the basket on the NIFTY 50.

## Daily report across asset classes

`python -m quantx report` researches each market below on free public data and writes a dated report, also shown on the Dashboard and the pages under Invest and trade. **It is research only: no part of it can place an order or change the paper account.** Figures are from the report of 24 December 2026.

| Market | What is done | Finding |
|---|---|---|
| Intraday shares | Four rules on two years of hourly NIFTY 50 bars, after costs | All four lose, by 0.09% to 0.17% a day traded |
| IPOs | 547 mainboard issues since February 2017, failures included | 73% closed day one above the offer; only 45% beat the NIFTY 50 over the following year |
| Mutual funds | Direct growth plans in four equity categories, against a Nifty 50 index fund | Past leaders did not reliably stay ahead; ten years is too few to prove or rule out skill |
| Bonds and Treasury bills | Yield ranges and rate sensitivity from NSE closing prices | Most exchange trades are too small to give a usable yield |
| Futures and options | Eight structures on NIFTY and BANKNIFTY monthly options since 2017, after costs, plus implied volatility, open interest and Greeks | None of 32 tests passes; the best score is 1.6 against 3.2 needed |
| Forecasts | Two models for the NIFTY 50 over 1, 5 and 20 sessions, and a ranking of NIFTY 200 shares | None beats quoting the usual rate |
| Company news | About 21,000 classified NSE filings since 2017 and what prices did next | Buying after any of 11 kinds of news has no proven edge |
| Long-term shares | Quality and price ranks within sector, red flags | A screen only; it cannot be backtested honestly on this data |
| Global markets, commodities, currencies, news | Delayed quotes and headlines | Context; never changes a verdict |

Verdicts are BUY, HOLD, SELL, WATCH, AVOID or NO-TRADE. Only a rule tested here can earn BUY, and only with a gain after costs and a score of at least 3.2, the paper desk's bar. Stale data cancels it. None does today.

To review your own shares, create `data/holdings.csv` with the columns `symbol,quantity,average_cost`. It stays on your computer, and no broker login is used.

### Forecasts and their record

Two models estimate the chance that the NIFTY 50 rises: a logistic regression on trend, volatility, India VIX and the US market, and "similar days", which looks up the 100 past days most like today. A third model ranks NIFTY 200 shares. All are tested walk-forward, on days they had not seen.

| Forecast | Best model right | Usual answer right | Score (needs 3.2) |
|---|---|---|---|
| NIFTY 50, 1 session | 51.3% | 50.8% | −1.4 |
| NIFTY 50, 5 sessions | 52.5% | 53.7% | −1.8 |
| NIFTY 50, 20 sessions | 58.2% | 59.9% | −1.2 |
| Share beats the middle share, 20 sessions | 51.0% | 50.0% | −0.1 |

"Usual answer" means always naming the more common result. The score compares forecast errors, so a model can be right slightly more often and still be worse. A model gets influence only once its score reaches 3.2. None has any today, so the published chance equals the historical rate. A [stricter test](docs/FORECASTS.md) found no skill in any forecast.

Each forecast is stored before the open in `data/forecasts.db`, with its inputs and model version. The database refuses edits, entries are chained by hash, and a forecast made after the open is rejected. Outcomes are added later and scored by day. Run the report between the US close (about 02:45 in India) and 09:15.

### Price sources

The default is free and needs no account. `python -m quantx provider` prints a few prices beside NSE's official closes. To use a broker's free price feed, create `.quantx/provider.json` in your user folder, outside this project:

```json
{"provider": "breeze", "app_key": "...", "secret_key": "...", "session": "..."}
```

or `{"provider": "angel", "api_key": "...", "auth_token": "..."}`. The adapters can call only the brokers' price and history addresses; orders, funds and holdings are refused in code. The broker's key itself may allow orders, so keep it private. QuantX never asks for a password, PIN or OTP. **The adapters have been tested on sample replies, not on a real account.** The Data checks page compares the providers.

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
- **Index closes.** All 12,345 closes of five indices are compared with NSE's daily index files. That found 38 the vendor had left out and 6 it had wrong, by up to 4.4% (India VIX). `fetch` corrects them and logs each one; the [corrections](audit/CORRECTIONS.md) show what changed.

## Run it

You need Python 3.12 or later and a C++20 compiler (on Windows, `g++` from MSYS2 UCRT64). In PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m quantx build      # compile the engine, run its tests and benchmark
.\.venv\Scripts\python.exe -m quantx fetch      # ten years of daily bars; the first run also downloads about 160 MB from NSE; later ones take about a minute
.\.venv\Scripts\python.exe -m quantx research   # every strategy on both universes, about a minute
.\.venv\Scripts\python.exe -m quantx paper --reset 250 --steps 250   # replay the paper desk; add --universe nifty50 for the other account
.\.venv\Scripts\python.exe -m quantx report     # every asset class; under a minute, but the first run downloads ten years of filings and takes several
.\.venv\Scripts\python.exe -m quantx serve      # http://localhost:8000
.\.venv\Scripts\python.exe -m pytest
```

### Everyday use

`python -m quantx open` starts QuantX if it is not running and opens it in the browser. On Windows, a desktop shortcut to `.venv\Scripts\python.exe` with the arguments `-m quantx open`, started in the project folder, does the same with a double-click; `web/icon.ico` is its icon. Closing the QuantX window stops it.

- The first page introduces QuantX. **Enter dashboard** opens the app, whose menu groups pages under Overview, Invest and trade, Portfolio, Research and Tools. The Help button explains the verdicts and replays the guided tour. Search (Ctrl K) finds shares, funds, IPOs, pages and definitions.
- **Update data** on the Dashboard runs `fetch`, `research` and `report` in turn, in about four minutes.
- **Each page** gives the answer first. The evidence, and the meaning of any technical word, open below it.
- **Phone access** lets a phone on the same Wi-Fi open the dashboard. It is off each time QuantX starts, and needs a password chosen on the computer. Only a salted hash of it is kept, in `~/.quantx/phone.json`. The link is plain HTTP, so use it only on Wi-Fi you trust, with a password used nowhere else.

- **Settings and data** holds the theme, the default stock list, the data dates and the list of connections.

QuantX is not deployed anywhere. [Putting QuantX on a server](docs/DEPLOYMENT.md) covers a domain, HTTPS and what to settle first.

### Safety of the dashboard

- Only this computer can open it, unless phone access is on. A request passed on by a proxy is never treated as the owner.
- Commands that change anything need a header that other websites cannot send. No other website may read the answers.
- Pages may run only QuantX's own scripts, and load nothing from other websites. There is no analytics.
- Error messages leave out folder names and code. The details stay in the QuantX window.

## How it fits together

| Path | Role |
|---|---|
| `engine/` | Order book: array price ladder, intrusive queues, three-level bitmap, lock-free SPSC ring. C ABI for Python. |
| `quantx/universe.py`, `nifty200.json`, `nse_archive.py` | Point-in-time membership of both indices; NSE's official prices, used for delisted stocks and to correct the vendor |
| `quantx/data.py` | Download, provenance hashes, repair of vendor errors, aligned panel |
| `quantx/costs.py` | STT, stamp duty, exchange, SEBI, GST and DP charges, spread and square-root impact |
| `quantx/backtest.py` | Standard backtester: decide at the close, trade from the next open, partial fills |
| `quantx/sim/` | Event-driven simulator: timed events, orders, and accounts for longs, shorts and futures. With the same assumptions it reproduces the standard backtester (`python audit/match_engines.py`). It can also trade at NSE's own prices with splits and payouts, dated charges, limit and stop orders, the day's real volume and stuck prices (`python audit/realistic_fills.py`), under the practice account's risk limits, with stops, targets and margin calls (`python audit/risk_limits.py`), and on real futures contracts with their own lots, margin, rolls and expiry (`python audit/futures_pairs.py`) |
| `quantx/simulator.py`, `sim/measure.py` | The Strategy simulator page: replays a strategy with chosen costs and rules, explains the difference from the standard backtester step by step, and keeps an append-only record of every run. [How it works](docs/SIMULATOR.md) |
| `quantx/nse_futures.py` | Downloads NSE's daily futures files into `data/futures/`, apart from the share prices. [What the data holds, its checks and its limits](docs/FUTURES_DATA.md) |
| `quantx/evidence.py` | Tests whether results are skill or luck: random twins, corrections for everything tried, market conditions, leak checks and an append-only record (`python audit/evidence_run.py`). [Method and findings](docs/EVIDENCE.md): no strategy is supported |
| `quantx/intel/skill.py` | Tests the price forecasts: log loss against the usual rate, 999 reruns on wrong outcomes, ranges, trading result and live record (`python audit/forecast_run.py`). [Method and findings](docs/FORECASTS.md): no forecast shows skill |
| `quantx/strategies.py`, `validation.py`, `research.py` | Strategies, statistical tests, and the protocol that joins them |
| `quantx/options.py` | Black-Scholes, binomial, Monte Carlo, Heston, implied volatility, multi-leg positions |
| `quantx/risk.py` | VaR, expected shortfall, Kupiec test, covariance shrinkage, risk parity, stress replay |
| `quantx/scanner.py`, `agents.py` | Setups scored on their own measured history; committee with risk veto |
| `quantx/paper.py` | Paper desk with stops, loss limits, kill switch and hash-chained audit log |
| `quantx/intel/` | Asset-class research: sources and data age, verdict rules, one module per market, forecasts and their record, filings, options tests, price providers, data checks, daily report |
| `quantx/api.py` | FastAPI service |
| `web/` | Landing page (`index.html`), legal pages and app (`app.html`), with no build step: `js/pages.js` holds the pages, `js/core.js` the shared parts, `css/base.css` the colours, type and controls every page shares |
| `quantx/site.py` | Security headers, public pages, search files and the production address |
| `quantx/access.py` | Who may open the dashboard: this computer always, a phone only when allowed and signed in |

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
- **Option tests** use NSE closing prices, which may be from different moments, and assume a half-spread of 1% of premium plus one tick. Margin is not modelled, and weekly options are not tested.
- **Filings** are classified by NSE's own category and keywords, not by reading the document, so a good and a bad result look alike until the price reacts. Another cause may explain a move.
- **India's inflation** is not shown, because the free official series found ends in December 2025. Policy, geopolitical and sector news appears as headlines only.
- **Nothing is real time.** The report uses end-of-day files and quotes delayed by an unstated amount. Every figure carries its source, time and status.
- **Intraday tests** use hourly bars, which hide the order of moves within the hour. The vendor omits first-hour volume, so VWAP and relative volume cannot be computed.
- **IPO listing gains** assume an allotment, which most applicants to popular issues do not get. Prospectuses, promoters and grey-market prices are not read, and SME issues are not studied.
- **Fund results** leave out funds that closed or merged, which flatters them. Expense ratios, holdings and managers are not in the source.
- **Company accounts** are today's version of past figures from an unofficial source. Six companies without usable accounts, and any demerged since their accounts, are left out by name.
- **Membership is updated by hand.** `fetch` stops with instructions when NSE's list no longer matches the recorded history.
- **The matching engine has no self-trade prevention**, because orders do not carry a participant. Its benchmark, a median of 23 million operations a second on the development machine (17.8 to 25.3 across nine runs), covers the matching core only: one thread, no network, risk checks or persistence. Through Python it is under one million.
- **Data source.** Yahoo Finance is unofficial and delayed. Differences from NSE below 1% are not corrected, and a few of 2-4% around rights issues remain.
- **Daily bars.** Spread and impact are modelled, not observed. The assumed half-spread is 2 basis points for liquid stocks and widens as traded value falls. If a day touches a stop, the fill assumes the stop price or the open, whichever is worse.
- **Costs.** 2026 rates apply to all history. Capital gains tax is excluded.
- **Pairs.** Short legs use spot prices as a stand-in for futures.
- **The scanner's setups were chosen with knowledge of the period**, so their measured edge is optimistic.
- **Agents are rules, not language models.** That makes decisions reproducible. They do not read news or filings; the daily report does, separately.

This is research software, not investment advice.
