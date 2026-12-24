"""Turkey's place among the world's traders and producers."""

import importlib.util

import pandas as pd

from hazelnut.ingest.store import REPO_ROOT

spec = importlib.util.spec_from_file_location("trade_ranks", REPO_ROOT / "scripts" / "trade_ranks.py")
trade_ranks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trade_ranks)


def test_rank_and_share_of_the_total():
    values = pd.Series({"Turkey": 30.0, "Italy": 50.0, "Spain": 20.0})
    assert trade_ranks.place(values, "Turkey") == (2, 0.3)


def test_codes_of_one_product_are_added_up():
    rows = [{"reporterCode": 792, "primaryValue": 5.0}, {"reporterCode": 792, "primaryValue": 7.0},
            {"reporterCode": 804, "primaryValue": 10.0}]
    assert trade_ranks.by_reporter(rows).to_dict() == {792: 12.0, 804: 10.0}


def test_only_totals_count():
    full = {"motCode": 0, "partner2Code": 0, "customsCode": "C00"}
    assert trade_ranks.is_total(full) and not trade_ranks.is_total(full | {"motCode": 1})
