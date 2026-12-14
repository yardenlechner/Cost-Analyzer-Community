"""Acceptance cases for IBM's traditional product-by-product capacity group calculation."""

import unittest
from decimal import Decimal
from itertools import product

from group_history import compare


def reference_hour(grouped_lpar3):
    # IBM examples give each partition’s contribution after individual limits.
    return {
        "cpc": "CPC1",
        "hour_utc": "2025-01-01T08:00:00+00:00",
        "roster_complete": True,
        "members": {
            "LPAR1": {"individual_msu": "25", "group": None},
            "LPAR2": {"individual_msu": "28", "group": "GRPA"},
            "LPAR3": {"individual_msu": str(grouped_lpar3), "group": "GRPA"},
        },
        "groups": {"GRPA": {"cap_msu": "70", "eligible": True}},
        "products": {
            "z/OS": {"LPAR1": True, "LPAR2": True, "LPAR3": True},
            "Db2": {"LPAR1": False, "LPAR2": True, "LPAR3": True},
            "Domino": {"LPAR1": False, "LPAR2": False, "LPAR3": True},
            "File Manager": {"LPAR1": True, "LPAR2": True, "LPAR3": False},
        },
    }


def results(config):
    return {row["product"]: row for row in compare(config)["results"]}


class GroupOracleTests(unittest.TestCase):
    def test_ibm_published_examples(self):
        # SCRT 30.1 Table 61 / Figure 277 (hour 80) and z/OS 2.5
        # Planning for Sub-Capacity Pricing, Table 24, p. 53 (hour 73).
        for hour, third, expected_domino in [(80, 44, 44), (73, 45, 45)]:
            with self.subTest(hour=hour):
                rows = results(reference_hour(third))
                expected = {"z/OS": 95, "Db2": 70, "Domino": expected_domino, "File Manager": 53}
                self.assertEqual(rows.keys(), expected.keys())
                for name, value in expected.items():
                    self.assertEqual(rows[name]["status"], "calculated")
                    self.assertEqual(Decimal(rows[name]["adjusted_msu"]), value)

        # SCRT 30.1 Figure 276, hour 51: all grouped members together
        # fall below their 70-MSU cap. The report retains both LPAR columns.
        nonbinding = reference_hour(39)
        nonbinding["members"]["LPAR1"]["individual_msu"] = 27
        expected_uncapped = {"z/OS": 94, "Db2": 67, "Domino": 39, "File Manager": 55}
        for name, row in results(nonbinding).items():
            with self.subTest(hour=51, name=name):
                self.assertEqual(Decimal(row["adjusted_msu"]), expected_uncapped[name])
                self.assertEqual(Decimal(row["contributors"]["groups"]["GRPA"]), 0)

    def test_figure_277_contributor_columns(self):
        rows = results(reference_hour(44))
        # Order: LPAR1, LPAR2, LPAR3, GRPA. IBM also shows a zero column
        # for the separate VSE LPAR, outside this three-member z/OS fixture.
        expected = {
            "z/OS": (25, 0, 0, 70),
            "Db2": (0, 0, 0, 70),
            "Domino": (0, 0, 44, 0),
            "File Manager": (25, 28, 0, 0),
        }
        for name, values in expected.items():
            with self.subTest(name=name):
                cells = rows[name]["contributors"]
                actual = [cells["lpars"][part] for part in ("LPAR1", "LPAR2", "LPAR3")]
                actual.append(cells["groups"]["GRPA"])
                self.assertEqual(tuple(map(Decimal, actual)), values)

    def test_evidence_guards_and_irrelevant_missing_data(self):
        config = reference_hour(44)
        config["roster_complete"] = False
        self.assertTrue(all(row["adjusted_msu"] is None for row in results(config).values()))
        config["roster_complete"] = True
        # Domino does not run in LPAR2. Missing LPAR2 individual MSU
        # must suppress Db2, but not Domino.
        del config["members"]["LPAR2"]["individual_msu"]
        rows = results(config)
        self.assertIsNone(rows["Db2"]["contributors"])
        self.assertEqual(Decimal(rows["Domino"]["adjusted_msu"]), 44)
        config["groups"]["GRPA"]["eligible"] = None
        self.assertIsNone(results(config)["Domino"]["adjusted_msu"])

    def test_each_product_subset_and_two_independent_groups(self):
        # Independent hand-computed contribution lookup tables. Include binding,
        # nonbinding and exactly-at-limit subsets, plus a fractional ungrouped row.
        config = reference_hour(44)
        config["members"] = {
            "A": {"individual_msu": "3", "group": "X"},
            "B": {"individual_msu": "8", "group": "X"},
            "C": {"individual_msu": "5", "group": "Y"},
            "D": {"individual_msu": "2", "group": "Y"},
            "E": {"individual_msu": "1.25", "group": None},
        }
        config["groups"] = {"X": {"eligible": True, "cap_msu": "8"}, "Y": {"eligible": True, "cap_msu": "6"}}
        x = {(False, False): 0, (True, False): 3, (False, True): 8, (True, True): 8}
        y = {(False, False): 0, (True, False): 5, (False, True): 2, (True, True): 6}
        config["products"] = {}
        expected = {}
        for mask in product((False, True), repeat=5):
            if any(mask):
                name = "".join(part for part, used in zip("ABCDE", mask) if used)
                config["products"][name] = dict(zip("ABCDE", mask))
                expected[name] = x[mask[:2]] + y[mask[2:4]] + (Decimal("1.25") if mask[4] else 0)
        rows = results(config)
        self.assertEqual(rows.keys(), expected.keys())
        for name, value in expected.items():
            with self.subTest(name=name):
                self.assertEqual(Decimal(rows[name]["adjusted_msu"]), value)

    def test_activity_unknown_is_not_inactive(self):
        config = reference_hour(44)
        config["products"]["Db2"]["LPAR1"] = None
        rows = results(config)
        self.assertEqual(rows["Db2"]["status"], "unresolved")
        self.assertIsNone(rows["Db2"]["adjusted_msu"])
        self.assertTrue(rows["Db2"]["reasons"])
        self.assertEqual(Decimal(rows["Domino"]["adjusted_msu"]), 44)


if __name__ == "__main__":
    unittest.main()
