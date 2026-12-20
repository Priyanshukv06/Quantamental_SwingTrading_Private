"""Regression cases from the first Cloud Run release attempt; no cloud writes."""

import ast
import datetime
import pathlib
import re
import unittest


ROOT = pathlib.Path(__file__).parent.parent


def load_function(filename, name, scope):
    tree = ast.parse((ROOT / filename).read_text(encoding='utf-8-sig'))
    node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), filename, 'exec'), scope)
    return scope[name]


class ReleaseRegressions(unittest.TestCase):
    def test_bigquery_field_names_do_not_collide_after_sanitizing(self):
        unique = load_function('4_fetch_fundamentals.py', 'unique_bq_columns', {'re': re})
        original = ['Cr R&D spend R&D expenditure total',
                    'Cr-R&D spend R&D expenditure total',
                    'SYMBOL', 'symbol', '123', '!!!']
        names = unique(original)
        self.assertEqual(names[:2], ['Cr_R_D_spend_R_D_expenditure_total',
                                     'Cr_R_D_spend_R_D_expenditure_total_2'])
        self.assertEqual(len(names), len(set(name.lower() for name in names)))
        self.assertEqual(names, unique(original))

    def test_pr_board_meeting_parser_keeps_wrapped_result_description(self):
        parse = load_function('5_fetch_and_clean_earnings.py', 'parse_pr_board_meetings',
                              {'re': re})
        payload = (b'COMPANY NAME SYMBOL : BM DATE : BM PURPOSE\n'
                   b'Example Limited EXAMPLE : 24-DEC-2026 : Financial Results To consider\n'
                   b'and approve quarterly results\n')
        rows = parse(payload, datetime.date(2026, 12, 18))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['bm_symbol'], 'EXAMPLE')
        self.assertEqual(rows[0]['bm_timestamp'], '2026-12-18')
        self.assertIn('quarterly results', rows[0]['bm_purpose'])


if __name__ == '__main__':
    unittest.main()
