"""Local source and failure-path checks; never connects to BigQuery."""

import ast
import datetime
import importlib.util
import pathlib
import re
import runpy
import types
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd
import requests


ROOT = pathlib.Path(__file__).parent.parent


def load_functions(filename, names, extra):
    tree = ast.parse((ROOT / filename).read_text(encoding="utf-8-sig"))
    selected = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    scope = dict(extra)
    exec(compile(ast.Module(body=selected, type_ignores=[]), filename, "exec"), scope)
    return scope


class PipelineChecks(unittest.TestCase):
    def test_index_feed_keeps_existing_table_on_empty_response(self):
        response = types.SimpleNamespace(text="exchange,segment,tradingsymbol,name,instrument_token\n",
                                         raise_for_status=lambda: None)
        with patch("requests.get", return_value=response), patch.object(pd.DataFrame, "to_gbq", create=True) as upload:
            with self.assertRaisesRegex(ValueError, "incomplete"):
                runpy.run_path(str(ROOT / "2_fetch_indices.py"))
            upload.assert_not_called()

    def test_stocks_browser_fallback_after_403(self):
        spec = importlib.util.spec_from_file_location("stocks", ROOT / "1_fetch_stocks.py")
        stocks = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(stocks)
        csv = "SYMBOL,NAME OF COMPANY,ISIN NUMBER,DATE OF LISTING\n"
        csv += "\n".join(f"S{i},Stock {i},INE{i:09d},01-Jan-2020" for i in range(1000))
        response = types.SimpleNamespace(text=csv, raise_for_status=lambda: None)
        with patch.object(stocks.requests, "get", side_effect=requests.HTTPError("403")), \
             patch.object(stocks.browser_requests, "get", return_value=response), \
             patch.object(stocks.time, "sleep"):
            self.assertEqual(len(stocks.fetch_nse_data()), 1000)

    def test_fundamentals_recheck_missing_quarter_without_forcing_current(self):
        scope = load_functions("4_fetch_fundamentals.py", {"_clean", "_clean_period", "should_scrape"}, {
            "re": re, "datetime": datetime.datetime, "timedelta": datetime.timedelta,
            "timezone": datetime.timezone, "ZoneInfo": ZoneInfo,
        })
        now = datetime.datetime(2026, 12, 16, tzinfo=ZoneInfo("Asia/Kolkata"))
        check = scope["should_scrape"]
        self.assertTrue(check("Jun 2026", "2026-12-01T00:00:00+00:00", now))
        self.assertFalse(check("Jun 2026", "2026-12-15T00:00:00+00:00", now))
        self.assertFalse(check("Sep 2026", "2026-12-01T00:00:00+00:00", now))

    def test_technicals_split_replacement_stages_before_delete(self):
        class FakeJob:
            def result(self):
                return None

        class Client:
            def __init__(self, fail_load=False):
                self.events = []
                self.fail_load = fail_load

            def load_table_from_dataframe(self, df, table, job_config=None):
                self.events.append("load")
                if self.fail_load:
                    raise RuntimeError("stage failed")
                return FakeJob()

            def query(self, sql):
                self.events.append(sql)
                return FakeJob()

        fake_bq = types.SimpleNamespace(LoadJobConfig=lambda **kw: kw)
        scope = load_functions("3_fetch_technicals.py", {"flush_batches"}, {
            "pd": pd, "bigquery": fake_bq, "GCP_PROJECT_ID": "test", "BQ_DATASET": "technicals",
        })
        rows = pd.DataFrame([{"symbol": "ABC", "date": datetime.date(2026, 12, 15),
                              "symbol_date": "ABC_2026-12-15", "open": 1, "high": 2,
                              "low": 1, "close": 2, "volume": 100}])
        failed = Client(fail_load=True)
        with patch("builtins.print"), self.assertRaisesRegex(RuntimeError, "stage failed"):
            scope["flush_batches"](failed, [rows], [], ["ABC"])
        self.assertEqual(failed.events, ["load"])
        working = Client()
        with patch("builtins.print"):
            scope["flush_batches"](working, [rows], [], ["ABC"])
        self.assertEqual(working.events[0], "load")
        self.assertIn("BEGIN TRANSACTION", working.events[1])
        self.assertIn("COMMIT TRANSACTION", working.events[1])

    def test_earnings_api_is_tried_after_homepage_403(self):
        class Response:
            def __init__(self, status, records=None):
                self.status_code = status
                self.records = records or []

            def json(self):
                return self.records

        class Session:
            calls = []

            def get(self, url, **kwargs):
                self.calls.append(url)
                if url == "https://www.nseindia.com/":
                    return Response(403)
                return Response(200, [{"bm_symbol": "ABC", "bm_date": "15-Dec-2026",
                                       "bm_purpose": "Financial Results"}])

        existing = pd.DataFrame([{"bm_symbol": "ABC", "bm_date": "14-Dec-2026",
                                  "bm_purpose": "Financial Results"}])
        fake_bq = types.SimpleNamespace(Client=lambda **kw: types.SimpleNamespace(
            query=lambda sql: types.SimpleNamespace(to_dataframe=lambda: existing)))
        scope = load_functions("5_fetch_and_clean_earnings.py", {"fetch_raw_data"}, {
            "requests": types.SimpleNamespace(Session=lambda **kw: Session()),
            "standard_requests": types.SimpleNamespace(Session=lambda **kw: Session()),
            "bigquery": fake_bq, "time": types.SimpleNamespace(sleep=lambda n: None),
            "pd": pd, "datetime": datetime.datetime, "timedelta": datetime.timedelta,
            "GCP_PROJECT_ID": "test", "BQ_RAW_TABLE": "test.earnings.raw",
        })
        result = scope["fetch_raw_data"]()
        self.assertEqual(len(result), 2)
        self.assertTrue(any("corporate-board-meetings" in url for url in Session.calls))


if __name__ == "__main__":
    unittest.main()
