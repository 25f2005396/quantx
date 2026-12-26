# NSE futures data

What was downloaded, how it was checked, and what it cannot tell. Numbers are from `python -m audit.futures_data --overlap` and `python audit/futures_pairs.py`, 26 December 2026.

## The dataset

| | |
|---|---|
| Source | NSE's own daily files (`nsearchives.nseindia.com`), free. The old format up to 5 July 2024, the new one from 8 July 2024 |
| Period | 26 December 2016 to 24 December 2026: 2,469 of 2,470 sessions |
| Kept | 1,382,324 stock futures rows on 354 shares and 41,585 index futures rows; 23,942 contracts |
| Dropped while reading | Options and volatility-index futures (109.9 million rows published in all) |
| Size | 1.78 GB downloaded, 45 MB kept |
| Place | `data/futures/daily/`, one file per session, apart from the share prices. `manifest.json` has the source, size and SHA-256 of every original file. `contracts.pkl` is worked out from them and can be deleted |

Prices are stored exactly as published. Nothing is filled in and there is no continuous series: every contract stands alone from its first day to its last.

## Checks

| Check | Result |
|---|---|
| File dated as asked, no duplicates, no empty cells, settlement price on every row | All pass |
| Sessions missing inside a contract's life | Only 30 March 2021 |
| Same day in both NSE formats (4 and 5 July 2024) | 557 contracts each, every price, volume and open interest equal |
| Settlement on the last day against NSE's share close | 20,832 expiries, all within 0.5% |
| Last row falls on the expiry day | 99.83%. The others are 17 shares that were merged, demerged or removed from futures trading |
| Expiry day | The last Thursday until August 2025, the last Tuesday since; the session before if that is a holiday. No exception, once the 187 contracts moved from 29 to 28 June 2023 are joined |
| Lot size worked out from trades against the one NSE states (since July 2024) | Equal on all 376,451 rows |
| Splits and bonuses against the share data | 97 of 99 the same. PC Jeweller (July 2017) and CONCOR (February 2019) could not be worked out |

## What the files do not say, and what is done about it

- **30 March 2021.** The daily file is not published at either address. Another NSE report for that day has traded prices but no settlement prices and no untraded contracts, so it was not mixed in. In a simulation nothing trades or settles that day.
- **Contracts that did not trade** (9% of rows). They have no price that day. NSE prints zeros or old numbers there; these are never used for trading. The official settlement price is used only to value a holding.
- **Trades without a quoted price** (0.09%). Agreed outside the quoted market. The day counts as not traded.
- **Lot sizes before July 2024** are not in the files. They are worked out from open interest and value traded, and accepted only when a single number fits. That gives 98.9% of quoted rows. The other contracts are not traded. Whether a lot can be proven is judged over the contract's whole life, which a trader at the time would not have needed: he knew the lot.
- **Large dividends.** NSE lowers futures prices for some, and the files do not say which. It is read from the price the evening before: 156 payouts on the shares used here. The limits this shows (about 10%, then 5%, then 2%) are the ones that were in force.
- **Margin rates** are not in the files, and NSE's history of them was not found. SEBI's rule in its October 2023 circular is applied to all years: six standard deviations scaled to two days, at least 14.2%, plus 3.5%. Extra margin before delivery, extra margin for illiquid shares and what brokers add are not included.
- **Delivery.** A stock future held to its last day is closed at the settlement price with delivery charges on the sale. Taking or giving the shares, and settlement in cash before delivery was phased in, are not modelled.
- **Open interest** does not carry over from one day to the next on some days in February to August 2019 and on 3 February 2020, across much of the market. Prices are not affected. Adjustments are not read from open interest on those days.
- **Bid and ask prices** are not in the files. Spread and impact are modelled, with the constants used for futures so far. Trades take place at the day's opening price, at up to 5% of the day's volume.
- **Shares without futures cannot be sold short.** On average 66% to 91% of NIFTY 200 members had a usable contract, depending on the year.

## Rolling

There is no assumed roll price. When five weekdays or fewer remain, the holding is sold and the same number of shares is bought in the next contract: two orders, each at its own opening price, each with charges and spread. If the next contract was not quoted or its lot is unknown, the old one is kept and it is tried again the next day; at the end it expires at the settlement price. The five days are a choice made before any result was seen, and no other value was tried.

## Pairs on real futures

The walk-forward run of the Strategies page, 25 January 2021 to 24 December 2026, Rs 1 crore. Cash alone earned 5.68% a year.

| Yearly return | NIFTY 200 | NIFTY 50 |
|---|---|---|
| On share prices, as published | 5.23% | 5.14% |
| Contracts, lots and rolls, no costs | 5.73% | 5.74% |
| + charges of the day | 5.58% | 5.65% |
| + margin earns no interest | 5.32% | 5.46% |
| + spread and volume limit (everything) | **4.49%** | **4.89%** |
| Everything, Rs 10 crore | 4.18% | 4.33% |
| Everything, one session later | 4.36% | 5.14% |
| Everything, pairs formed only from shares with futures | 4.35% | 4.89% |

Pairs earns less than cash on real futures, by 1.1 and 0.7 points a year. It was rejected on share prices and stays rejected. In the NIFTY 200 many positions could not be taken as asked, because the share had no usable future or one lot was too large, so some pairs were held with one side only. The settings of each period were chosen on share prices. No margin call occurred: margin took 5% of the account on average and 17% at most. The published results on the Strategies page are unchanged.
