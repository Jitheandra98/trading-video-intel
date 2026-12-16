import pandas as pd

from tvie.detectors.news import near_news, nfp_dates


def test_nfp_first_friday():
    d = nfp_dates(2022, 2022)
    assert d.loc[d["date"] == "2022-03-04"].shape[0] == 1          # first Friday of March 2022
    assert all(pd.Timestamp(x).weekday() == 4 for x in d["date"])


def test_near_news_window():
    idx = pd.date_range("2022-03-04 13:00", "2022-03-04 16:00", freq="15min", tz="UTC")   # 08:30 NY = 13:30 UTC (EST)
    df = pd.DataFrame({"open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0}, index=idx)
    hit = near_news(df, ["NFP"], 30, 60)
    on = [t.strftime("%H:%M") for t, h in zip(idx, hit) if h]
    assert on[0] == "13:00" and on[-1] == "14:30"
