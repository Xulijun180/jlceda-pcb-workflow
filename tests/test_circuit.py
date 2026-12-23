import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import circuit


class CircuitTests(unittest.TestCase):
    def setUp(self):
        self.rules = json.loads((ROOT / "references/circuit.md").read_text(encoding="utf-8")
                                .split("```json")[1].split("```")[0])
        parts = {ref: {"mpn": mpn, "bom": "yes"} for ref, mpn in
                 zip(["U1", "U2", "R1", "C1"], ["MCU-X", "IC", "RES-X", "CAP-X"])}
        pins = {"U1.1": "VDD", "U1.3": "SDA", "U1.4": "TX", "U2.2": "TX",
                "C1.1": "GND", "C1.2": "VDD", "R1.1": "SDA", "R1.2": "VDD"}
        self.data = {"pass": True, "schematic": {"pass": True, "parts": parts, "pins": pins}}

    def test_good(self):
        result = circuit.audit(self.data, self.rules)
        self.assertTrue(result["pass"], result)
        self.assertEqual(result["measurements"][0]["effective_nF"], 82)

    def test_incomplete(self):
        for rules in [None, {}, {"bad": 1}, {"approved": {}}, {"firmware": {"X.1": "GND"}},
                      {"catalog": self.rules["catalog"]}, {"pullups": [None]}]:
            self.assertFalse(circuit.audit(self.data, rules)["pass"])
        self.data["pass"] = False
        self.assertFalse(circuit.audit(self.data, self.rules)["pass"])

    def test_failures(self):
        self.rules["levels"][0]["peak_max"] = 4.0
        self.rules["firmware"]["U1.3"] = "CLK"
        self.rules["approved"]["U1"] = ["OTHER"]
        self.rules["catalog"]["CAP-X"]["effective_nF"] = 25
        self.data["schematic"]["pins"]["R1.1"] = "GND"
        report = circuit.audit(self.data, self.rules)
        self.assertFalse(report["pass"])
        self.assertEqual(len(report["issues"]), 5, report)

    def test_parallel(self):
        self.data["schematic"]["parts"]["R2"] = {"mpn": "RES-X", "bom": "yes"}
        self.data["schematic"]["pins"].update({"R2.1": "SDA", "R2.2": "VDD"})
        self.rules["pullups"][0]["refs"].append("R2")
        report = circuit.audit(self.data, self.rules)
        self.assertAlmostEqual(report["measurements"][1]["ohm"], 2350)
        self.rules["pullups"][0]["min_ohm"] = 3300
        self.assertFalse(circuit.audit(self.data, self.rules)["pass"])

    def test_unlisted_parallel(self):
        self.rules["catalog"]["RES-X"]["ohm"] = 10000
        self.rules["pullups"][0].update(min_ohm=9000, max_ohm=11000)
        self.data["schematic"]["parts"]["R2"] = {"mpn": "RES-X", "bom": "yes"}
        self.data["schematic"]["pins"].update({"R2.1": "VDD", "R2.2": "SDA"})
        failed = circuit.audit(self.data, self.rules)
        self.assertFalse(failed["pass"])
        self.assertIn("omitted parallel resistor R2", failed["issues"][0])
        self.rules["pullups"][0]["refs"].append("R2")
        actual = circuit.audit(self.data, self.rules)
        self.assertFalse(actual["pass"])
        self.assertAlmostEqual(actual["measurements"][1]["ohm"], 5000)


if __name__ == "__main__":
    unittest.main()
