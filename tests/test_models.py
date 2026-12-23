import json,sys,unittest
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"scripts"))
from spice_models import build,value
from em_review import review

class Spice(unittest.TestCase):
    def setUp(self):
        self.base=root/"assets/sim"
        def read(f):return json.loads((self.base/f).read_text(encoding="utf-8-sig"))
        self.job=read("tran-model.json")
        self.library=read("models.json")
        self.report=read("filter-check.json")
    def generate(self):return build(self.report,self.job,self.library,self.base)
    def test_mapping(self):
        deck,nodes,manifest=self.generate()
        self.assertIn(f"XU1 {nodes['B']} {nodes['OUT']} 0 DEMO_BUFFER",deck)
        self.assertAlmostEqual(manifest["C1"]["SI"],1e-6)
    def test_si(self):
        for v,k,x in [("10mΩ","R",.01),("5MΩ","R",5e6),("100nF","C",1e-7),("1μH","L",1e-6)]:
            self.assertAlmostEqual(value(v,k),x)
    def test_no_model(self):
        self.library.clear()
        self.assertRaises(ValueError,self.generate)
    def test_hash(self):
        self.library["DEMO-BUFFER"]["sha256"]="0"*64
        self.assertRaises(ValueError,self.generate)
    def test_pinmap(self):
        self.library["DEMO-BUFFER"]["pins"]=["1","2","2"]
        self.assertRaises(ValueError,self.generate)
    def test_terminals(self):
        self.library["DEMO-BUFFER"]["terminals"].reverse()
        self.assertRaises(ValueError,self.generate)
    def test_omitted(self):
        self.report["schematic"]["omitted"]=["R3"]
        self.assertRaises(ValueError,self.generate)
    def test_bad_measure(self):
        self.job["measures"]={}
        self.assertRaises(ValueError,self.generate)
    def test_unchecked(self):
        self.report["pass"]=False
        self.assertRaises(ValueError,self.generate)
    def test_wrong_unit(self):
        self.assertRaises(ValueError,value,"3uH","C")
    def test_stimulus(self):
        self.job["sources"][0]["series_ohm"]=-1
        self.assertRaises(ValueError,self.generate)
    def test_missing_net(self):
        self.report["schematic"]["pins"]["R1.1"]=""
        self.assertRaises(ValueError,self.generate)
    def test_unknown_mpn(self):
        self.report["schematic"]["parts"]["U1"]["mpn"]="OTHER"
        self.assertRaises(ValueError,self.generate)
    def test_bad_name(self):
        self.job["analysis"]["probes"]={"x\nquit": {"net":"A","at":0}}
        self.job["measures"]={"x\nquit":[0,1]}
        self.assertRaises(ValueError,self.generate)

