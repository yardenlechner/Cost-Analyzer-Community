"""Documented NO89 controls are activity declarations, never coverage evidence."""
from copy import deepcopy
import csv
from datetime import datetime
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from cost_analyzer import build
from model_commands import load
from no89_commands import import_commands
from scrt_reference import model_digest
import smf70
import smf89
from test_exclude89 import EXAMPLES, MAPPING, SMF70, SMF89, TEN, hour, payload
from test_exclude89_commands import read_report

ROOT = EXAMPLES.parent
MODEL = EXAMPLES / "no89-command-model.json"
COMMAND = EXAMPLES / "no89-commands.txt"
PRODUCT = "DEMO-DECLARED"
A1 = {"cpc": "CPC-A", "lpar": "DEMOA1"}
A2 = {"cpc": "CPC-A", "lpar": "DEMOA2"}
B1 = {"cpc": "CPC-B", "lpar": "DEMOB1"}


def peaks(files):
    return {r["cpc"]: r for r in payload(files)["peaks"] if r["product"] == PRODUCT}


def audit(files, hour=TEN):
    return {row["lpar"]: (row["active"], row["reason"])
            for row in csv.DictReader(io.StringIO(files["product-audit.csv"].decode()))
            if row["hour"] == hour and row["product"] == PRODUCT}


def cli(output, model=MODEL, command=COMMAND, more=()):
    args = [sys.executable, str(ROOT/"cost_analyzer.py"), str(SMF70), str(SMF89),
            "--map", str(MAPPING), "--model", str(model), "--no89-commands", str(command),
            "--out", str(output), *more]
    return subprocess.run(args, capture_output=True,text=True,timeout=10)


class No89Commands(unittest.TestCase):
    def test_bmc_documented_forms_with_explicit_synthetic_site_bindings(self):
        model = json.loads(MODEL.read_text())
        model["cpcs"]["CPC-B"].append("LPAR3")
        model["cpcs"]["CPC-B"].append("LPAR4")
        site = model["no89_command_map"]
        site["products"] = {name: name for name in (
            "5697-WSZ", "5655-018", "5655-018:S00151M", "5655-018:S00151N", "5655-DB2:S00MVJ4")}
        for name in site["products"]:
            model["products"][name] = {}
        three, four = (dict(cpc="CPC-B",lpar=f"LPAR{number}") for number in (3,4))
        for command, name, scope in (
            ("NO89 5697-WSZ=LPAR1,LPAR2","5697-WSZ",[A1,A2]),
            ("NO89 5697-WSZ=AB37:LPAR1,CD17:LPAR2","5697-WSZ",[A1,B1]),
            ("NO89 5697-WSZ=2827-2AB37:LPAR1,2817-5CD17:DEMOB1","5697-WSZ",[A1,B1]),
            ("NO89 5655-018=*ALL","5655-018","ALL"),
            ("NO89 5655-018=AB37:*ALL","5655-018",[A1,A2]),
            ("NO89 5655-018:S00151M=*ALL","5655-018:S00151M","ALL"),
            ("NO89 5655-018:S00151N=1234:*ALL","5655-018:S00151N",[B1,three,four]),
            ("NO89 5655-DB2:S00MVJ4=AB37:LPAR1,CD17:LPAR3","5655-DB2:S00MVJ4",[A1,three]),
            ("NO89 5655-DB2:S00MVJ4=LPAR1,LPAR2,LPAR3,LPAR4","5655-DB2:S00MVJ4",[A1,A2,three,four]),
        ):
            with self.subTest(command=command):
                configured = deepcopy(model)
                mapping = configured["no89_command_map"]
                if "1234:" in command:
                    mapping["cpcs"]["3906-F1234"] = mapping["cpcs"].pop("2817-5CD17")
                if "CD17:LPAR2" in command:
                    mapping["lpars"]["CPC-B"] = {"LPAR2":"DEMOB1"}
                data = b"\xef\xbb\xbf\r\n" + command.lower().encode() + b"\r\n"
                effective, lines = import_commands(data,configured)
                activity = dict(type="no89",members=scope)
                self.assertEqual(effective["products"][name]["activity"],activity)
                self.assertEqual(lines,[dict(line=2,product_id=name.split(":")[0],
                                           feature_code=name.partition(":")[2] or None,product=name,activity=activity)])
                self.assertNotIn("activity",model["products"][name])

    def test_cli_import_matches_ordinary_model_results_and_preserves_source_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            imported, authored, commands = (root / name for name in ("import.zip","authored.zip","no89.txt"))
            original = b"\xef\xbb\xbf\r\n" + COMMAND.read_bytes().replace(b"\n",b"\r\n")
            commands.write_bytes(original)
            run = cli(imported,command=commands)
            self.assertEqual(run.returncode,0,run.stderr)
            build([SMF70,SMF89],authored,EXAMPLES/"evidence-model.json",MAPPING)
            files, baseline = map(read_report,(imported,authored))
            for name in ("capacity.json","activity.csv","product-audit.csv","intervals.csv","registrations.csv","hourly-msu.json"):
                self.assertEqual(files[name],baseline[name],name)
            self.assertEqual(files["no89-commands.txt"],original)
            self.assertEqual(peaks(files)["CPC-A"]["peak_msu"], "100")
            self.assertEqual(peaks(files)["CPC-A"]["hours"], [TEN])
            self.assertEqual(peaks(files)["CPC-B"]["peak_msu"], "0")
            self.assertEqual(audit(files),{
                "DEMOA1":("1","no89_declaration"),"DEMOA2":("0","no89_declaration"),"DEMOB1":("0","no89_declaration")})
            source, effective, _ = load(MODEL,no89=commands)
            self.assertEqual(payload(files,"no89-import.json")["source_lines"][0]["line"],2)
            digests = payload(files,"input-digests.json")
            self.assertEqual(digests["no89_commands_sha256"],sha256(original).hexdigest())
            self.assertEqual(digests["source_model_sha256"],model_digest(source))
            self.assertEqual(digests["model_sha256"],model_digest(effective))
            self.assertNotIn("no89-commands.txt",baseline)
            self.assertIn(b"Imported NO89 product membership",files["summary.html"])
            self.assertNotIn(b"Imported NO89 product membership",baseline["summary.html"])

    def test_missing_registration_and_missing_capacity_are_different_and_never_invent_a_peak(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root/"report.zip"

            def filter_records(source, target, keep):
                with source.open("rb") as stream:
                    target.write_bytes(b"".join(r for r in smf70.iter_records(stream) if keep(r)))
                return target

            missing = filter_records(SMF89,root/"missing89.rdw",lambda r: not any(
                (row[smf89.COLUMNS.index("sid")],row[smf89.COLUMNS.index("usage_start_local")])==("DM01",TEN)
                for row in smf89.rows(r)))
            build([SMF70,missing],output,MODEL,MAPPING,no89_commands=COMMAND)
            files = read_report(output)
            self.assertEqual(audit(files)["DEMOA1"],("","missing_recording_coverage"))
            self.assertEqual(hour(payload(files))["lpar_means"]["DEMOA1"],"100")
            self.assertIsNone(hour(payload(files))["product_means"].get(PRODUCT))
            self.assertEqual(peaks(files)["CPC-A"]["peak_msu"],"85")
            self.assertFalse(peaks(files)["CPC-A"]["coverage_complete"])

            identity = smf70.read_mapping(MAPPING)

            def present_cpu(r):
                sample = smf70.parse_record(r,identity)
                return not (sample.sid=="DM01" and sample.start==datetime.fromisoformat(TEN))

            no_cpu = filter_records(SMF70,root/"missing70.rdw",present_cpu)
            build([no_cpu,SMF89],output,MODEL,MAPPING,no89_commands=COMMAND)
            files = read_report(output)
            self.assertEqual(audit(files)["DEMOA1"],("1","no89_declaration"))
            self.assertIsNone(hour(payload(files))["product_means"].get(PRODUCT))
            self.assertEqual(peaks(files)["CPC-A"]["peak_msu"],"85")
            self.assertFalse(peaks(files)["CPC-A"]["coverage_complete"])

            build([SMF70],output,MODEL,MAPPING,no89_commands=COMMAND)
            files = read_report(output)
            self.assertEqual(audit(files)["DEMOA1"],("","missing_recording_coverage"))
            self.assertIsNone(peaks(files)["CPC-A"]["peak_msu"])

    def test_coexistence_peaks_and_audit_and_shared_identity_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = json.loads(MODEL.read_text())
            source["exclude89_command_map"] = dict(cpcs={"2827-2AB37":"CPC-A"},products={"5697-WSZ":PRODUCT})
            config, exclude, out = (root / name for name in ("model.json","ex.txt","report.zip"))
            config.write_text(json.dumps(source))
            command = b"EXCLUDE89 CPC=AB37 IMAGE_ID=LPAR1 PRODUCT_ID=5697-WSZ START=2025/01/10/10 RESUME=2025/01/10/11"
            exclude.write_bytes(command)
            run = cli(out,config,more=("--exclude89-commands",str(exclude)))
            self.assertEqual(run.returncode,0,run.stderr)
            files = read_report(out)
            self.assertEqual(audit(files)["DEMOA1"],("1","no89_declaration"))
            self.assertEqual(hour(payload(files))["product_exclusions"][PRODUCT]["status"],"excluded")
            self.assertEqual(peaks(files)["CPC-A"]["peak_msu"],"85")
            self.assertEqual(payload(files,"input-digests.json")["exclude89_commands_sha256"],sha256(command).hexdigest())
            self.assertEqual(payload(files,"input-digests.json")["source_model_sha256"],model_digest(source))
            self.assertEqual(payload(files,"input-digests.json")["no89_commands_sha256"],sha256(COMMAND.read_bytes()).hexdigest())
            self.assertEqual(files["exclude89-commands.txt"],command)

            changes = (
                ("cpcs",{"2827-2AB37":"CPC-B"},"maps disagree on CPC"),
                ("cpcs",{"2827-2AB37":"CPC-A","3906-0AB37":"CPC-B"},"multiple full serials"),
                ("lpars",{"CPC-A":{"LPAR1":"DEMOA2"}},"maps disagree.*LPAR"),
                ("products",{"5697-WSZ":"DEMO-REGISTERED"},"maps disagree on IBM product"),
            )
            for key, values, error in changes:
                with self.subTest(key=key):
                    changed = dict(source,exclude89_command_map={**source["exclude89_command_map"],key:values})
                    config.write_text(json.dumps(changed))
                    with self.assertRaisesRegex(ValueError,error):
                        load(config,exclude89=exclude,no89=COMMAND)

    def test_external_reductions_replay_rejects_conflicting_no89_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            model, out, cap, active, alternate = (root / name for name in (
                "model.json", "report.zip", "capacity.json", "activity.csv", "different.txt"))
            source=json.loads(MODEL.read_text())
            source["reduction_policy"]=json.loads((EXAMPLES/"reductions-model.json").read_text())["reduction_policy"]
            model.write_text(json.dumps(source))
            build([SMF70,SMF89],out,model,MAPPING,no89_commands=COMMAND)
            files=read_report(out)
            cap.write_bytes(files["capacity.json"])
            active.write_bytes(files["activity.csv"])
            alternate.write_text("NO89 5697-WSZ=*ALL")
            args=[sys.executable,str(ROOT/"reductions.py"),str(cap),str(model),str(EXAMPLES/"reductions.csv")]

            def reduction(command, *options):
                return subprocess.run([*args,"--no89-commands",str(command),*options],capture_output=True,text=True,timeout=10)

            same=reduction(COMMAND,"--activity",str(active))
            self.assertEqual(same.returncode,0,same.stderr)
            self.assertIn("gross_observed_peak_msu",same.stdout)
            mismatch=reduction(alternate,"--activity",str(active))
            self.assertEqual(mismatch.returncode,2,mismatch.stderr)
            self.assertIn("supplied NO89 scope contradicts resolved activity",mismatch.stderr)
            self.assertIn("requires the original report's resolved --activity",reduction(COMMAND).stderr)

    def test_invalid_inputs_fail_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            out, commands, config = (root / name for name in ("report.zip","no89.txt","model.json"))
            out.write_bytes(b"keep old report")
            source=json.loads(MODEL.read_text())
            for text, error in (
                (b"","no commands"),(b"\xff","line 1.*UTF-8"),
                (b"5697-WSZ=LPAR1","line 1.*Model Builder"),
                (b"NO89 5697-WSZ=","line 1.*Model Builder"),
                (b"NO89 5697-WSZ=*NONE","line 1.*invalid LPAR"),
                (b"NO89 5697-WSZ=*ALL,LPAR1","line 1.*cannot be combined"),
                (b"NO89 5697-WSZ=AB37:LPAR1,LPAR1","line 1.*duplicate resolved"),
                (b"NO89 5697-WSZ=LPAR1\nNO89 5697-WSZ=LPAR2","line 2.*duplicate NO89"),
                (b"NO89 5697-WSZ=LPAR1,\nLPAR2","line 1.*comma-separated"),
                (b"NO89 5697-WSZ=FFFF:LPAR1","line 1.*no explicit mapping"),
                (b"NO89 5697-WSZ=DM01","line 1.*unknown or ambiguous unqualified"),
                (b"NO89 5697-WSZ=AB37:DEMOA1","line 1.*model alias"),
                (b"NO89 5697-WSZ:S00151M=*ALL","line 1.*no explicit mapping"),
                (b"NO89 5655-018=*ALL","line 1.*no explicit mapping"),
            ):
                with self.subTest(text=text):
                    commands.write_bytes(text)
                    run = cli(out,command=commands)
                    self.assertEqual(run.returncode,2,run.stderr)
                    self.assertRegex(run.stderr,error)
                    self.assertEqual(out.read_bytes(),b"keep old report")
            for patch, error in (
                (dict(cpcs={**source["cpcs"],"CPC-B":["LPAR1"]}),"ambiguous unqualified"),
                (dict(no89_command_map={**source["no89_command_map"],"cpcs":{"2827-2AB37":"CPC-A","2817-5AB37":"CPC-B"}}),"ambiguous"),
                (dict(products={**source["products"],PRODUCT:{"activity":{"type":"no89","members":"NONE"}}}),"already has modeled activity"),
            ):
                with self.subTest(error=error):
                    config.write_text(json.dumps({**source,**patch}))
                    commands.write_text("NO89 5697-WSZ=" + ("LPAR1" if "unqualified" in error else "AB37:LPAR1"))
                    run = cli(out,config,commands)
                    self.assertEqual(run.returncode,2,run.stderr)
                    self.assertRegex(run.stderr,error)
                    self.assertEqual(out.read_bytes(),b"keep old report")
            run = cli(out,more=("--activity",str(out)))
            self.assertRegex(run.stderr,"NO89.*manual product activity")
            original = COMMAND.read_bytes()
            try:
                with self.assertRaisesRegex(ValueError,"output collides with an input"):
                    build([SMF70,SMF89],COMMAND,MODEL,MAPPING,no89_commands=COMMAND)
            finally:
                self.assertEqual(COMMAND.read_bytes(),original)


if __name__ == "__main__":
    unittest.main()
