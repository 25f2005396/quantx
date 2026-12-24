"""Index closes: gaps and errors are corrected from NSE's files and logged. Synthetic data only."""
import numpy as np
import pandas as pd

from quantx import data, nse_archive

DAYS = pd.bdate_range("2026-12-14", periods=6, name="date")
TRUE = pd.Series([100.0, 101, 102, 103, 104, 105], DAYS)


def bars(close):
    return pd.DataFrame({"open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 0.0, "adj": close})


def test_missing_and_wrong_closes_are_corrected_and_logged():
    b = bars(TRUE.copy()).drop(DAYS[2])
    b.loc[DAYS[4], ["close", "adj"]] = 103.0
    out, log = nse_archive.reconcile_index(b, TRUE)
    pd.testing.assert_series_equal(out["close"], TRUE, check_names=False, check_freq=False)
    assert [(x["date"], x["fix"], x["vendor"]) for x in log] == [("2026-12-16", "index close missing", None), ("2026-12-18", "index close wrong", 103.0)]
    assert np.isnan(out.at[DAYS[2], "open"])                        # not invented
    assert nse_archive.reconcile_index(out, TRUE)[1] == []          # running again changes nothing


def test_rounding_and_days_without_an_official_value_are_left_alone():
    official = TRUE.copy()
    official.iloc[1] = np.nan
    out, log = nse_archive.reconcile_index(bars(TRUE + 0.004), official)
    assert log == [] and out["close"].iloc[1] == 101.004


def test_index_file_is_read_whatever_the_case():
    text = 'Index Name,Index Date,Closing Index Value\nNIFTY 50,23-12-2026,25526.0\nIndia VIX,23-12-2026,13.07\nNifty Bank,23-12-2026,-\n'
    assert nse_archive.index_day(text) == {"^NSEI": 25526.0, "^INDIAVIX": 13.07}


def test_a_gap_nobody_can_fill_is_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "DATA", tmp_path)
    monkeypatch.setattr(nse_archive, "closed", lambda: pd.DatetimeIndex([]))
    official = pd.DataFrame({k: TRUE for k in data.INDICES})
    official.loc[DAYS[2]] = np.nan
    monkeypatch.setattr(nse_archive, "index_closes", lambda s: official.reindex(s))
    for k in data.INDICES:
        bars(TRUE).drop([DAYS[2], DAYS[3]]).to_csv(tmp_path / f"{k.strip('^')}.csv")
    files = {k: {"sha256": "old"} for k in data.INDICES}
    log = data.correct_indices(files, DAYS)
    assert [x["fix"] for x in log["^NSEI"]] == ["index close missing", "index close unavailable, previous one carried forward"]
    assert all(f["sha256"] != "old" for f in files.values())
