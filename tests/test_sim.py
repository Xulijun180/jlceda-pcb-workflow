import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from passive import resistor_deck

class ResistorTest(unittest.TestCase):
    def setUp(self):
        self.s={"parts":{"R1":{"value":"1MΩ","bom":"yes"}},"pins":{"R1.1":"3V3","R1.2":"GND"}}
        self.r={"pass":True,"designChecked":True,"schematic":self.s}
        self.c={"drive":"3V3","ground":"GND","volts":3.3}

    def test_mega_and_milli(self):
        for v,ohms in [("1MΩ","1000000.0"),("1mΩ","0.001"),("10kΩ","10000.0")]:
            self.s["parts"]["R1"]["value"]=v
            self.assertIn("R1 n0 0 "+ohms,resistor_deck(self.r,self.c)[0])

    def test_missing_check(self):
        self.r["designChecked"]=False
        self.assertRaises(ValueError,resistor_deck,self.r,self.c)

    def test_mixed(self):
        self.s["parts"]["C1"]={"value":"10uF","bom":"yes"}
        self.s["pins"].update({"C1.1":"3V3","C1.2":"GND"})
        self.assertRaises(ValueError,resistor_deck,self.r,self.c)

    def test_injection(self):
        self.s["parts"]["R1"]["value"]="1k\n.control"
        self.assertRaises(ValueError,resistor_deck,self.r,self.c)

    def test_unpopulated(self):
        self.s["parts"]["R1"]["bom"]="no"
        self.assertRaises(ValueError,resistor_deck,self.r,self.c)

    def test_disconnected(self):
        self.s["parts"]["R2"]={"value":"100","bom":"yes"}
        self.s["pins"].update({"R2.1":"A","R2.2":"B"})
        self.assertRaises(ValueError,resistor_deck,self.r,self.c)
