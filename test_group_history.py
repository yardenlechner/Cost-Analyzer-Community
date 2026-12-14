import unittest
from group_history import compare,example


class GroupEvidenceTests(unittest.TestCase):
    def test_equal_cap_keeps_member_contributions(self):
        data=example()
        data["members"]["LPAR3"]["individual_msu"]=42
        row=compare(data)["results"][1]
        self.assertEqual(row["adjusted_msu"],"70")
        self.assertEqual(row["contributors"]["groups"]["GRPA"],"0")
        self.assertEqual(row["contributors"]["lpars"]["LPAR3"],"42")

    def test_missing_active_msu_affects_only_its_products(self):
        data=example()
        del data["members"]["LPAR1"]["individual_msu"]
        rows=compare(data)["results"]
        self.assertIsNone(rows[0]["adjusted_msu"])
        self.assertEqual(rows[1]["adjusted_msu"],"70")
        self.assertIsNone(rows[3]["contributors"])

    def test_partial_roster_and_activity_never_become_zero(self):
        data=example()
        del data["products"]["Domino"]["LPAR1"]
        rows=compare(data)["results"]
        self.assertIn("unknown_product_activity:LPAR1",rows[2]["reasons"])
        self.assertEqual(rows[3]["status"],"calculated")
        data["roster_complete"]=False
        self.assertTrue(all(r["status"]=="unresolved" for r in compare(data)["results"]))

    def test_fractional_sums_and_separate_groups(self):
        data=example()
        data["groups"]["B"]={"eligible":True,"cap_msu":"25.1"}
        data["members"]["LPAR1"].update(group="B",individual_msu="25.3")
        data["groups"]["GRPA"]["cap_msu"]="70.01"
        row=compare(data)["results"][0]
        self.assertEqual(row["adjusted_msu"],"95.11")
        self.assertEqual(row["contributors"]["groups"],{"GRPA":"70.01","B":"25.1"})

    def test_unknown_and_malformed_evidence(self):
        data=example()
        data["groups"]["GRPA"]["eligible"]=False
        self.assertIsNone(compare(data)["results"][0]["adjusted_msu"])
        data["groups"]["GRPA"]["eligible"]="false"
        with self.assertRaises(ValueError):
            compare(data)
        data=example()
        data["members"]["LPAR2"]["group"]="OTHER"
        with self.assertRaises(ValueError):
            compare(data)
