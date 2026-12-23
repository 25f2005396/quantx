import json
from pathlib import Path

import pandas as pd
import pytest

from quantx import universe as u

HERE = Path(__file__).parent
OFFICIAL = {s: json.loads((HERE / f"{s}_official.json").read_text()) for s in u.UNIVERSES}
CASES = [(s, d) for s, days in OFFICIAL.items() for d in days if d >= u.START]


@pytest.mark.parametrize("slug,day", CASES)
def test_matches_nse_file_archived_that_day(slug, day):
    # DUMMY rows are NSE's zero-price placeholders between a demerger and the new listing.
    official = {u.RENAMED.get(s, s) for s in OFFICIAL[slug][day] if not s.startswith("DUMMY")}
    assert u.get(slug).members_on(day) == official


@pytest.mark.parametrize("slug,least", [("nifty50", 15), ("nifty200", 11)])
def test_snapshots_span_the_history(slug, least):
    days = [d for s, d in CASES if s == slug]
    assert len(days) >= least and min(days) < "2018" and max(days) > "2026"


def test_membership_frame_changes_on_the_effective_date():
    d = pd.bdate_range("2016-12-23", "2026-12-22")
    m = u.NIFTY50.membership(d, u.NIFTY50.everyone())
    assert (m.sum(axis=1) == 50).all()
    assert m.loc["2023-07-12", "HDFC"] and not m.loc["2023-07-13", "HDFC"] and m.loc["2023-07-13", "LTM"]
    assert m.loc["2020-03-18", "YESBANK"] and not m.loc["2020-03-19", "YESBANK"]


def test_nifty200_always_holds_200_companies_and_every_nifty50_member():
    d = pd.bdate_range("2016-12-23", "2026-12-22")
    m = u.NIFTY200.membership(d, u.NIFTY200.everyone())
    assert (m.drop(columns="TATAMTRDVR").sum(axis=1) == 200).all()
    assert set(u.NIFTY50.everyone()) <= set(m.columns)
    assert not (u.NIFTY50.membership(d, list(m.columns)) & ~m).to_numpy().any()


def test_revoked_announcements_never_took_effect():
    assert "IREDA" not in u.NIFTY200.members_on("2024-03-28")
    assert "BSE" in u.NIFTY200.members_on("2024-03-28")
    assert "IDEA" in u.NIFTY200.members_on("2024-09-30") and "CENTRALBK" not in u.NIFTY200.members_on("2024-09-30")


@pytest.mark.parametrize("slug", u.UNIVERSES)
def test_unrecorded_change_is_refused(slug):
    x = u.get(slug)
    now = x.members_on("2100-01-01")
    x.check_current(now)
    with pytest.raises(RuntimeError, match="NEWCO"):
        x.check_current(now - {"TCS"} | {"NEWCO"})


@pytest.mark.parametrize("slug", u.UNIVERSES)
def test_every_past_member_has_a_sector(slug):
    x = u.get(slug)
    assert set(x.everyone()) - x.members_on("2100-01-01") <= set(x.past_sectors)
