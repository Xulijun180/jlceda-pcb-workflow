import tempfile
import unittest
import sys
import zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from jlc import validate_files


class FabTests(unittest.TestCase):
    def make(self,directory,layers):
        report=dict(files=[],review=dict(layers=[1,15,16,17,18,2],viaCount=2))
        for name in ("Gerber.zip","BOM.xlsx","Positions.xlsx"):
            path=directory/name
            with zipfile.ZipFile(path,"w") as z:
                for item in (layers if name.endswith(".zip") else ["xl/workbook.xml","xl/worksheets/sheet1.xml"]):
                    z.writestr(item,b"test")
            report["files"].append(dict(name=name,bytes=path.stat().st_size))
        return report

    def test_missing_copper_or_drills(self):
        layers=["a.GTL","b.GBL","edge.GKO","via.DRL","i.G1","i.G2","i.G3","i.G4"]
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)
            validate_files(self.make(p,layers),p,"export")
            for item in layers:
                with self.assertRaises(ValueError):
                    validate_files(self.make(p,[n for n in layers if n!=item]),p,"export")
