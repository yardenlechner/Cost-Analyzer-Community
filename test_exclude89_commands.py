"""The two public BMC command examples and the ordinary Workbench import path."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from cost_analyzer import build
from exclude89_commands import import_commands, read_site_model
from scrt_reference import model_digest
from test_exclude89 import EXAMPLES, MAPPING, PRODUCT, RULE, SMF70, SMF89, TEN, ELEVEN, peak, payload, hour
from test_product_export_browser import run_browser_page

ROOT = EXAMPLES.parent
MODEL = EXAMPLES / "exclude89-command-model.json"
COMMAND_PATH = EXAMPLES / "exclude89-commands.txt"
DOCUMENTED = (
    "EXCLUDE89 CPC=F123 IMAGE_ID=LPARA,LPARB\n"
    + "\u00a0"*18 + "PRODUCT_ID=5655-018,5697-WSZ \n"
    + "\u00a0"*18 + "START=2020/01/15/10 \u00a0\n"
    + "\u00a0"*18 + "RESUME=2020/01/15/12\n"
    + "\u00a0"*18 + "ACTIVE=Y",
    "EXCLUDE89 CPC=FE77 IMAGE_ID=*ALL\n"
    + "\u00a0"*18 + "PRODUCT_ID=*ALL\n"
    + "\u00a0"*18 + "START=2020/12/02/10\n"
    + "\u00a0"*18 + "RESUME=2020/12/02/12\n"
    + "\u00a0"*18 + "ACTIVE=Y",
)
SPECIFIC = b" ".join(COMMAND_PATH.read_bytes().split())


def read_report(path):
    with ZipFile(path) as report:
        return {name: report.read(name) for name in report.namelist()}


def run_cli(model, commands, output):
    return subprocess.run(
        [sys.executable, str(ROOT / "cost_analyzer.py"), str(SMF70), str(SMF89),
         "--out", str(output), "--model", str(model), "--map", str(MAPPING),
         "--exclude89-commands", str(commands)], capture_output=True, text=True, timeout=10)


class Exclude89Commands(unittest.TestCase):
    def test_exact_bmc_examples_with_synthetic_site_bindings(self):
        model = read_site_model(MODEL)
        resolved, audit = import_commands(b"\xef\xbb\xbf" + b"\r\n\r\n".join(s.replace("\n", "\r\n").encode() for s in DOCUMENTED), model)
        self.assertEqual(audit, [dict(rule=1, line=1, end_line=5), dict(rule=2, line=7, end_line=11)])
        self.assertNotIn("exclude89", model)
        self.assertEqual(resolved["exclude89"], [
            dict(cpc="CPC-A", lpars=["DEMOA1", "DEMOA2"], products=["DEMO-REGISTERED", "DEMO-DECLARED"],
                 start="2020-01-15T10:00:00", resume="2020-01-15T12:00:00", active=True),
            dict(cpc="CPC-B", lpars="*ALL", products="*ALL", start="2020-12-02T10:00:00",
                 resume="2020-12-02T12:00:00", active=True),
        ])

    def test_original_command_is_archived_and_equivalent_to_explicit_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            imported, manual, baseline = [root / f"{k}.zip" for k in ("imported", "manual", "baseline")]
            result = run_cli(MODEL, COMMAND_PATH, imported)
            self.assertEqual(result.returncode, 0, result.stderr)
            source = read_site_model(MODEL)
            manual_config = root / "manual.json"
            manual_model = dict(source, exclude89=[dict(RULE, active=True)])
            manual_config.write_text(json.dumps(manual_model))
            build([SMF70, SMF89], manual, manual_config, MAPPING)
            build([SMF70, SMF89], baseline, MODEL, MAPPING)
            imported_files, manual_files, baseline_files = map(read_report, (imported, manual, baseline))
        self.assertEqual(imported_files["capacity.json"], manual_files["capacity.json"])
        self.assertEqual(imported_files["exclude89-commands.txt"], COMMAND_PATH.read_bytes())
        self.assertEqual(payload(imported_files, "exclude89-import.json"),
                         dict(exclude89=[dict(RULE, active=True)], source_lines=[dict(rule=1, line=1, end_line=5)]))
        digests = payload(imported_files, "input-digests.json")
        self.assertEqual(digests["exclude89_commands_sha256"], sha256(COMMAND_PATH.read_bytes()).hexdigest())
        self.assertEqual(digests["source_model_sha256"], model_digest(source))
        self.assertEqual(digests["model_sha256"], model_digest(manual_model))
        self.assertNotIn("exclude89-import.json", baseline_files)
        self.assertEqual((peak(payload(baseline_files))["peak_msu"], peak(payload(baseline_files))["hours"]), ("155", [TEN]))
        self.assertEqual((peak(payload(imported_files))["peak_msu"], peak(payload(imported_files))["hours"]), ("145", [ELEVEN]))
        ten = hour(payload(imported_files))
        self.assertEqual((ten["product_means"][PRODUCT], ten["product_exclusions"][PRODUCT]["raw_product_msu"]), ("55", "155"))
        for name in ("intervals.csv", "registrations.csv", "activity.csv", "product-audit.csv", "hourly-msu.json"):
            self.assertEqual(imported_files[name], baseline_files[name], name)

    def test_active_defaults_explicit_aliases_overlap_and_unknown(self):
        model = read_site_model(MODEL)
        rules = [
            b"exclude89 active=n resume=2025/01/10/11 cpc=01f123 start=2025/01/10/10",
            b"ExClUde89 cPc = f123 image_id=lpara, lparb product_id=5655-018, 5697-wsz start=2025/01/10/10 resume=2025/01/10/11",
            SPECIFIC.replace(b"ACTIVE=Y", b""),
            b"EXCLUDE89 CPC=01FE77 START=2025/01/10/08 RESUME=2025/01/10/09",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            command, config, output = (root / f for f in ("commands.txt", "model.json", "report.zip"))
            # DEMOA2 is unknown for the first hour when completeness is not asserted.
            config.write_text(json.dumps(dict(model, registration_extract_complete=False)))
            first_hour = SPECIFIC.replace(b"/10/10", b"/10/08").replace(b"/10/11", b"/10/09")
            rules.append(first_hour.replace(b"IMAGE_ID=LPARA", b"IMAGE_ID=*ALL"))
            command.write_bytes(b"\n".join(rules))
            result = run_cli(config, command, output)
            self.assertEqual(result.returncode, 0, result.stderr)
            files = read_report(output)
        imported = payload(files)
        self.assertFalse(imported["exclude89"][0]["active"])
        self.assertEqual(imported["exclude89"][3]["lpars"], "*ALL")
        self.assertEqual(imported["exclude89"][3]["products"], "*ALL")
        self.assertEqual(hour(imported)["product_exclusions"][PRODUCT]["matches"],
                         {"2": ["DEMOA1", "DEMOA2"], "3": ["DEMOA1"]})
        self.assertEqual(hour(imported, "2025-01-10T08:00:00")["product_exclusions"][PRODUCT]["status"], "unknown_activity")

    def test_reject_unknown_and_ambiguous_ownership_without_guessing(self):
        model = read_site_model(MODEL)
        model["exclude89_command_map"]["cpcs"]["21F123"] = model["exclude89_command_map"]["cpcs"].pop("01FE77")
        with self.assertRaisesRegex(ValueError, "line 1.*ambiguous"):
            import_commands(SPECIFIC, model)
        full = SPECIFIC.replace(b"CPC=F123", b"CPC=01F123")
        self.assertEqual(import_commands(full, model)[0]["exclude89"][0]["cpc"], "CPC-A")
        with self.assertRaisesRegex(ValueError, "line 1.*no explicit mapping"):
            import_commands(SPECIFIC.replace(b"CPC=F123", b"CPC=CPC-A"), model)
        with self.assertRaisesRegex(ValueError, "line 1.*no explicit mapping"):
            import_commands(full.replace(b"5655-018", b"5694-A01"), model)
        with self.assertRaisesRegex(ValueError, "line 1.*IMAGE_ID"):
            import_commands(full.replace(b"LPARA", b"DM01"), model)
        with self.assertRaisesRegex(ValueError, "line 1.*model alias"):
            import_commands(full.replace(b"LPARA", b"DEMOA1"), model)
        directly_named = dict(model, exclude89_command_map=dict(model["exclude89_command_map"], lpars={}))
        resolved, _ = import_commands(full.replace(b"LPARA", b"DEMOA1"), directly_named)
        self.assertEqual(resolved["exclude89"][0]["lpars"], ["DEMOA1"])
        model["exclude89_command_map"]["lpars"]["CPC-A"].pop("LPARB")
        model["exclude89_command_map"]["lpars"]["CPC-A"]["DEMOA1"] = "DEMOA2"
        with self.assertRaisesRegex(ValueError, "conflicting LPAR"):
            import_commands(full, model)

    def test_continuations_errors_refer_to_physical_line(self):
        model = read_site_model(MODEL)
        cases = [
            (b"CPC=F123", "line 1.*orphan"),
            (SPECIFIC + b"\n\nSTART=2025/01/10/10", "line 3.*orphan"),
            (b"EXCLUDE89 CPC=F123\n  PRODUCT_ID=5655-018\n  SYSTEM=DM01", "line 3.*unknown parameter SYSTEM"),
            (b"EXCLUDE89 CPC=F123\n  CPC=F123", "line 2.*duplicate parameter CPC.*line 1"),
            (b"EXCLUDE89 CPC=F123\n  PRODUCT_ID=5655-018\n" + SPECIFIC, "line 1.*missing required"),
            (b"EXCLUDE89 CPC=F123\n  START=2025/01/10/10\n  RESUME=2025/01/10/99", "line 3.*invalid site-clock hour"),
        ]
        for data, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                import_commands(data, model)

    def test_atomic_line_context_and_cli_output_collision(self):
        model = read_site_model(MODEL)
        examples = [
            (SPECIFIC.replace(b"EXCLUDE89", b"EXCLUDE"), "expected the Model Builder EXCLUDE89 command"),
            (SPECIFIC.replace(b"LPARA", b"(LPARA)"), "invalid IMAGE_ID"),
            (SPECIFIC.replace(b"LPARA", b"*ALL,LPARA"), "cannot be mixed"),
            (SPECIFIC.replace(b"5655-018", b"DM000001"), "invalid PRODUCT_ID"),
            (SPECIFIC.replace(b"2025/01/10/10", b"2025/02/30/10"), "invalid site-clock hour"),
            (SPECIFIC.replace(b"2025/01/10/10", b"2025/01/10/99"), "invalid site-clock hour"),
            (SPECIFIC.replace(b"2025/01/10/11", b"2025/01/10/10"), "START must precede"),
            (SPECIFIC.replace(b"/10/11", b"/10/11:00"), "expected yyyy/mm/dd/hh"),
            (SPECIFIC.replace(b"ACTIVE=Y", b"ACTIVE=true"), "ACTIVE must be Y or N"),
            (SPECIFIC.replace(b"ACTIVE=Y", b"CPC=F123"), "duplicate parameter CPC"),
            (SPECIFIC.replace(b"ACTIVE=Y", b"SYSTEM=F123"), "unknown parameter SYSTEM"),
            (SPECIFIC.split(b" RESUME")[0], "missing required parameter RESUME"),
            (SPECIFIC+b" \xff", "expected UTF-8"),
            (b"//JCL", "expected the Model Builder EXCLUDE89 command"),
        ]
        for malformed, message in examples:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, "line 3.*"+message):
                import_commands(SPECIFIC+b"\n\n"+malformed, model)
        with self.assertRaisesRegex(ValueError, "no commands"):
            import_commands(b"\n\n ", model)
        with self.assertRaisesRegex(ValueError, "cannot be combined"):
            import_commands(SPECIFIC, dict(model, exclude89=[RULE]))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out, control = root / "report.zip", root / "bad.txt"
            out.write_bytes(b"valid prior contents")
            control.write_bytes(SPECIFIC+b"\nEXCLUDE")
            rejected = run_cli(MODEL, control, out)
            self.assertEqual(rejected.returncode, 2)
            self.assertIn("EXCLUDE89 commands line 2", rejected.stderr)
            self.assertEqual(out.read_bytes(), b"valid prior contents")
            rejected = run_cli(MODEL, control, control)
            self.assertEqual(rejected.returncode, 2)
            self.assertIn("output collides with an input", rejected.stderr)
            duplicate = root / "duplicate.json"
            duplicate.write_text('{"exclude89_command_map":{},"exclude89_command_map":{}}')
            rejected = run_cli(duplicate, COMMAND_PATH, out)
            self.assertEqual(rejected.returncode, 2)
            self.assertIn("duplicate JSON key", rejected.stderr)

    def test_external_reductions_replays_command_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = json.loads((EXAMPLES / "reductions-model.json").read_text())
            model["exclude89_command_map"] = read_site_model(MODEL)["exclude89_command_map"]
            config = root / "model.json"
            config.write_text(json.dumps(model))
            out = root / "report.zip"
            reductions = EXAMPLES / "reductions.csv"
            build([SMF70, SMF89], out, config, MAPPING, credits=reductions, exclude89_commands=COMMAND_PATH)
            files = read_report(out)
            for name in ("capacity.json", "activity.csv", "exclude89-commands.txt"):
                (root / name).write_bytes(files[name])
            replayed = subprocess.run([sys.executable, str(ROOT / "reductions.py"), str(root / "capacity.json"),
                str(config), str(reductions), "--activity", str(root / "activity.csv"),
                "--exclude89-commands", str(root / "exclude89-commands.txt")],
                capture_output=True, text=True, timeout=10)
            self.assertEqual(replayed.returncode, 0, replayed.stderr)
            self.assertEqual(json.loads(replayed.stdout), payload(files, "adjustments.json"))


@unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
class Exclude89CommandsBrowser(unittest.TestCase):
    def test_monthly_peak_and_line_audit_in_chromium(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report.zip"
            build([SMF70, SMF89], out, MODEL, MAPPING, exclude89_commands=COMMAND_PATH)
            page = read_report(out)["summary.html"].decode()
        probe = """<script>
(async()=>{
 const rows=id=>Array.from(document.querySelectorAll('#'+id+' tbody tr'),
      tr=>Array.from(tr.cells,td=>td.textContent));
 document.querySelector('[data-view="monthly"]').click();
 await new Promise(resolve=>addEventListener('hashchange',resolve,{once:true}));
 const month=rows('monthReport');
 document.querySelector('[data-view="quality"]').click();
 await new Promise(resolve=>addEventListener('hashchange',resolve,{once:true}));
 const rules=rows('exclusionRules');
 await fetch('/result',{method:'POST',body:JSON.stringify({month,rules})});
})().catch(e=>fetch('/result',{method:'POST',body:JSON.stringify({error:String(e)})}));
</script>"""
        result = run_browser_page(page + probe, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("month", result, result)
        row = next(r for r in result["month"] if r[:2] == ["CPC-A", PRODUCT])
        self.assertEqual(row[2:4], ["145 [1]", ELEVEN.replace("T", " ")])
        self.assertEqual(result["rules"][0][:5], ["1", "1–5", "CPC-A", "DEMOA1", PRODUCT])
