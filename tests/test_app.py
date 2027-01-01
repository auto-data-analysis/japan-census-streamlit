"""集計結果とページの動作を確認するテスト。

期待値はDuckDBを使わず、CSVから直接計算して比べる。
"""

import csv
from collections import defaultdict
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src import query

ROOT = Path(__file__).parent.parent
RAW = ROOT / "data" / "raw"
TREND_PAGE = str(ROOT / "pages" / "1_就業者数推移.py")
RANKING_PAGE = str(ROOT / "pages" / "2_都道府県別ランキング.py")
INJECTION = "x' OR '1'='1"


def read(name: str) -> list[dict[str, str]]:
    with open(RAW / name, encoding="utf-8-sig", newline="") as f:
        return [{k: v.strip() for k, v in r.items()} for r in csv.DictReader(f)]


REGIONS = {r["region_code"]: r["region"] for r in read("master_region.csv")}
PREFS_BY_REGION = defaultdict(list)
for row in read("master_pref.csv"):
    PREFS_BY_REGION[REGIONS[row["region_code"]]].append(row["pref"])


def load_fact() -> list[tuple[str, str, str, int, int]]:
    """(労働力状態, 性別, 都道府県, 年, 値) の一覧を返す。"""
    labor = {r["cat01_code"]: r["labor_status"] for r in read("master_labor_status.csv")}
    gender = {r["cat02_code"]: r["gender"] for r in read("master_gender.csv")}
    pref = {r["area_code"]: r["pref"] for r in read("master_pref.csv")}
    year = {r["time_code"]: int(r["year"]) for r in read("master_year.csv")}
    return [
        (
            labor[r["cat01_code"]],
            gender[r["cat02_code"]],
            pref[r["area_code"]],
            year[r["time_code"]],
            int(r["value"] or 0),
        )
        for r in read("fact_Population_Census_of_Japan.csv")
        if r["cat01_code"] in labor
        and r["cat02_code"] in gender
        and r["area_code"] in pref
        and r["time_code"] in year
    ]


FACT = load_fact()
STATUSES = sorted({f[0] for f in FACT})


def expected_trend(status, start, end, prefs=None):
    total = defaultdict(lambda: [0, 0])
    for s, g, p, y, v in FACT:
        if s == status and start <= y <= end and y % 5 == 0:
            if prefs is None or p in prefs:
                total[y][0 if g == "男" else 1] += v
    return [(y, *total[y]) for y in sorted(total)]


def rows(df):
    return [tuple(int(v) for v in r) for r in df.itertuples(index=False)]


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("prefs", [None, ["東京都"], ["東京都", "大阪府"]])
def test_gender_trend(status, prefs):
    actual = query.fetch_gender_trend(status, 1960, 2010, prefs)
    assert rows(actual) == expected_trend(status, 1960, 2010, prefs)


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("gender", ["男性", "女性"])
def test_pref_ranking(status, gender):
    actual = query.fetch_pref_ranking(status, gender, 2010, 10)
    expected = sorted(
        (v for s, g, _, y, v in FACT if (s, g, y) == (status, gender[0], 2010)),
        reverse=True,
    )[:10]
    assert [int(v) for v in actual["value"]] == expected


@pytest.mark.parametrize("region", list(REGIONS.values()))
def test_pref_by_region(region):
    assert query.get_pref_by_region(region) == PREFS_BY_REGION[region]


def test_all_prefs():
    assert len(query.get_pref_by_region(None)) == 47


def test_injection_string_matches_nothing():
    assert query.get_pref_by_region(INJECTION) == []
    assert query.fetch_gender_trend(INJECTION, 1950, 2020).empty
    assert query.fetch_gender_trend("就業者", 1950, 2020, [INJECTION]).empty
    assert query.fetch_pref_ranking(INJECTION, "男性", 2010, 10).empty


@pytest.mark.parametrize(
    ("region", "selected"),
    [("全国", []), ("東北", []), ("東北", ["青森県"])],
)
def test_trend_page_uses_selected_area(region, selected):
    """地方だけを選んだときに、その地方の集計になることを確認する。"""
    at = AppTest.from_file(TREND_PAGE, default_timeout=60).run()
    at.selectbox[0].set_value(region).run()
    if selected:
        at.multiselect[0].set_value(selected).run()
    assert not at.exception

    prefs = selected or (None if region == "全国" else PREFS_BY_REGION[region])
    start, end = at.select_slider[0].value
    actual = rows(at.dataframe[0].value.reset_index())
    assert actual == expected_trend(at.radio[0].value, start, end, prefs)


def test_ranking_page_runs():
    at = AppTest.from_file(RANKING_PAGE, default_timeout=60).run()
    assert not at.exception
    assert len(at.dataframe[0].value) == 10
