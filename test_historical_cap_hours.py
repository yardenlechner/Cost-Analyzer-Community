"""Public Table 61 and Figure 34 checks for hourly candidate reductions."""
from datetime import datetime, timedelta, timezone
import json
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_group_product_demo import write_inputs
from historical_cap_hours import reduction_counts, render_cap_hours
from historical_products import group_hour
from historical_view import product_section
from make_demo import ebcdic
from test_historical_group_product_acceptance import capture as changing_capture, TIMES


def product_reports(prepare):
    with TemporaryDirectory() as tmp:
        source, model = prepare(Path(tmp))
        output = Path(tmp) / "report.zip"
        build([source], output, model, historical=True)
        with ZipFile(output) as archive:
            reports = json.loads(archive.read("historical-caps.json"))["product_period_peaks"]
    return {r["product"]: r for r in reports}


class HistoricalCapHours(unittest.TestCase):
    def test_table_61_hour_80_individual_and_group_reductions(self):
        products = product_reports(write_inputs)
        central = "2024-10-05T08:00:00+00:00"
        for product, lpars, groups in (
            ("z/OS", {"LPAR2", "LPAR3"}, {"LGRPA"}),
            ("Db2", {"LPAR2", "LPAR3"}, {"LGRPA"}),
            ("File Manager", {"LPAR2"}, set()),
            ("Domino", {"LPAR3"}, set()),
        ):
            with self.subTest(product=product):
                # Four quarter-hour records per writer still count as one reduced hour.
                counts = products[product]["cap_reduction_hours"]
                for kind, expected in (("lpars", lpars), ("groups", groups)):
                    for name, cell in counts[kind].items():
                        self.assertEqual(cell["reduced_hours_utc"], [central] if name in expected else [])
                        self.assertEqual(cell["period_reduced_hours"], int(name in expected))
                        self.assertEqual(cell["unresolved_hours_utc"], [])

    def test_unknown_equal_and_inactive_are_distinct(self):
        for fault, expected_unknown in ((None, []), ("cap", TIMES[:1]), ("presence", TIMES[1:2])):
            with self.subTest(fault=fault):
                product = product_reports(lambda d: changing_capture(d, fault))["TEST"]
                counts = product["cap_reduction_hours"]
                group = counts["groups"]["FLEET"]
                reduced = [TIMES[0], TIMES[2]] if fault != "cap" else [TIMES[2]]
                self.assertEqual(group["reduced_hours_utc"], reduced)
                self.assertEqual(group["observed_reduced_hours"], len(reduced))
                self.assertEqual(group["unresolved_hours_utc"], expected_unknown)
                self.assertEqual(group["period_reduced_hours"], None if fault else 2)
                # A disagreement between group writers leaves individual evidence usable.
                individual = counts["lpars"]["LPAR1"]
                self.assertEqual(individual["reduced_hours_utc"], TIMES[:1])
                self.assertEqual(individual["unresolved_hours_utc"], TIMES[1:2] if fault == "presence" else [])
                html = render_cap_hours(product, {t: f"hour-{i}" for i, t in enumerate(TIMES)})
                for t in reduced + expected_unknown:
                    self.assertIn(f'href="#hour-{TIMES.index(t)}"', html)
                self.assertNotIn('href="#hour-3"', html)  # confirmed inactive
                if fault is None:
                    self.assertNotIn('href="#hour-1"', html)  # exactly at the group limit

    def test_conflicting_group_keeps_an_independent_groups_count(self):
        def add_other_group(directory):
            binary, model = changing_capture(directory, "cap")
            data = bytearray(binary.read_bytes())
            offset = 0
            while offset < len(data):
                length = struct.unpack_from(">H", data, offset)[0]
                if data[offset + 5] == 70:
                    first, width, _ = struct.unpack_from(">IHH", data, offset + 60)
                    third = offset + first + 2 * width
                    data[third + 56] = 0x40
                    data[third + 60:third + 68] = ebcdic("OTHER", 8)
                    struct.pack_into(">I", data, third + 68, 5)
                offset += length
            binary.write_bytes(data)
            return binary, model

        report = product_reports(add_other_group)["TEST"]
        counts = report["cap_reduction_hours"]["groups"]
        self.assertEqual(counts["OTHER"]["period_reduced_hours"], 3)
        self.assertEqual(counts["OTHER"]["reduced_hours_utc"], TIMES[:3])
        self.assertIsNone(counts["FLEET"]["period_reduced_hours"])
        self.assertEqual(counts["FLEET"]["unresolved_hours_utc"], TIMES[:1])

    def test_known_group_subtotal_can_prove_only_a_strict_reduction(self):
        writers = {p: dict(status="member", group="G") for p in ("A", "B")}
        groups = {"G": dict(status="consistent_observations", limit_msu=5)}
        for value, expected in ((6, True), (5, None), (4, None)):
            hour = dict(individual_candidate_fraction=None, issues=["B: unresolved individual capacity"],
                        contributors=[dict(lpar="A", individual_candidate_fraction=[value, 1]),
                                      dict(lpar="B", individual_candidate_fraction=None)])
            result = group_hour(hour, writers, groups)
            self.assertIsNone(result["group_candidate_fraction"])
            self.assertIs(result["group_reductions"]["G"], expected)
            # Follow the same rendered hour target that a reduced/unknown count links to.
            report_hour = dict(hour, **result, hour_utc=TIMES[0], hour_local=TIMES[0],
                               active_lpars=["A", "B"], raw_msu=None, individual_candidate_msu=None)
            for member in report_hour["contributors"]:
                member.update(raw_msu=None, individual_candidate_msu=None)
            rank = dict(eligible_hours=0, peak_hours_utc=[], second_distinct_hours_utc=[])
            peak = dict(product="TEST", cpc="CPC", expected_hours=1, hours=[report_hour],
                        raw=rank, individual_candidate=rank, group_candidate=rank)
            anchors = {("CPC", p, TIMES[0]): (f"writer-{p}", {}) for p in writers}
            rendered = product_section(0, peak, anchors)
            writer_row = rendered.split('<tr id="product-0-hour-0">')[1].split("</tr>")[0]
            state = "Reduction proved" if expected else "Reduction unresolved"
            self.assertIn(f"G · {state}</strong>. Known subtotal {value} MSU from A.", writer_row)
            self.assertIn("Group limit 5 MSU. Unresolved member amounts for B.", writer_row)


    def test_fallback_reduction_does_not_establish_individual_enforcement(self):
        part = dict(lpar="A", raw_fraction=[21, 2], individual_candidate_fraction=[10, 1],
                    individual_comparison_basis="available_capacity_mean")
        hour = dict(hour_utc=TIMES[0], contributors=[part], group_details=[], group_candidate_fraction=[10, 1])
        count = reduction_counts([hour], ["A"], [])["lpars"]["A"]
        self.assertEqual(count["unresolved_hours_utc"], TIMES[:1])
        self.assertEqual(count["observed_reduced_hours"], 0)
        self.assertIsNone(count["period_reduced_hours"])

    def test_figure_34_printed_counts_on_a_reconstructed_schedule(self):
        # IBM prints counts, not their chronology. Eight synthetic hours can
        # realize those counts; nothing here establishes the original hour roster.
        start = datetime(2024, 10, 2, tzinfo=timezone.utc)
        lpars = ("LPAR1", "LPAR3", "LPAR2")  # S5 printed column order
        for product, members, expected in (("z/OS", lpars, [4, 8, 7]),
                                           ("Db2", lpars[1:], [0, 8, 7])):
            hours = []
            for i in range(8):
                contributors = [dict(lpar=lpar, raw_fraction=[21 if i < stop else 20, 2],
                                     individual_candidate_fraction=[10, 1],
                                     individual_comparison_basis="configured_defined_capacity")
                                for lpar, stop in zip(lpars, (4, 8, 7)) if lpar in members]
                hours.append(dict(hour_utc=(start + timedelta(hours=i)).isoformat(),
                                  contributors=contributors, group_reductions={}, active_group_membership_known=True))
            counts = reduction_counts(hours, lpars, ["LGRPA"])
            with self.subTest(product=product):
                self.assertEqual([counts["lpars"][p]["period_reduced_hours"] for p in lpars], expected)
                self.assertEqual(counts["groups"]["LGRPA"]["period_reduced_hours"], 0)
