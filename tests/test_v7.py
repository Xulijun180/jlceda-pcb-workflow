import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from importlib.util import find_spec

import engineering as eng

deps = all(find_spec(x) for x in ("PIL", "numpy", "scipy", "shapely"))
if deps:
    import outer


def board():
    ids = [1, 15, 16, 2]
    rows = []
    for i, l in enumerate([1, 361, 15, 362, 16, 363, 2]):
        rows.append(
            {
                "kind": "copper" if i % 2 == 0 else "dielectric",
                "layerId": l,
                "zIndex": i,
                "thickness": 1 if i % 2 == 0 else 5,
                "permittivity": 4.1,
            }
        )
    return {
        "units": "mil",
        "pcbId": "p",
        "stackupConsistent": True,
        "copperLayers": ids,
        "stackup": {"unit": "mil", "layers": rows},
        "nonLinearNets": [],
        "diffPairs": [],
        "outline": {
            "ids": ["edge"],
            "bbox": {"minX": 0, "minY": 0, "maxX": 320, "maxY": 240},
        },
        "nets": ["D+", "D-"],
        "pours": [],
        "vias": [],
        "tracks": [],
        "components": [],
    }


def track(net, y, layer=1):
    return {
        "id": net,
        "net": net,
        "startX": 40,
        "startY": y,
        "endX": 280,
        "endY": y,
        "layer": layer,
        "lineWidth": 8,
    }


class PowerTests(unittest.TestCase):
    def setUp(self):
        self.rules = json.loads((ROOT / "assets/orion-review.json").read_text())[
            "powerBudget"
        ]
        self.rules.pop("decoupling")
        self.check = {
            "pcb": {
                "pins": {
                    "U2.1": "VBUS",
                    "U2.5": "3V3",
                    "U2.2": "GND",
                    "R9.1": "3V3",
                    "R9.2": "RS_A",
                    "R10.1": "RS_B",
                    "R10.2": "GND",
                }
            }
        }

    def run_case(self):
        return eng.audit(board(), self.check, "powerBudget", self.rules)

    def test_stress(self):
        r = self.run_case()
        self.assertFalse(r["pass"])
        self.assertAlmostEqual(r["regulators"][0]["lossW"], 0.302925)
        self.assertAlmostEqual(r["bias"][0]["idleMinV"], 0.21780, places=4)
        self.assertEqual(len(r["issues"]), 2)

    def test_positive(self):
        self.rules["regulators"][0]["thetaJA"] = 100
        self.rules["bias"][0]["pullMaxOhm"] = 330
        self.assertTrue(self.run_case()["pass"])

    def test_wrong_rail(self):
        self.check["pcb"]["pins"]["U2.5"] = "other"
        self.assertTrue(self.run_case()["incomplete"])

    def test_headroom(self):
        self.rules["regulators"][0]["vinMin"] = 3.4
        self.assertLess(self.run_case()["regulators"][0]["margins"]["dropoutV"], 0)

    def test_bad_number(self):
        self.rules["regulators"][0]["ratedA"] = float("nan")
        self.assertTrue(self.run_case()["incomplete"])


@unittest.skipUnless(deps, "Optional numerical packages unavailable")
class RouterTests(unittest.TestCase):
    def setUp(self):
        self.b = board()
        for i, x in enumerate([40, 280]):
            self.b["components"].append(
                {
                    "ref": "J" + str(i),
                    "pads": [
                        {
                            "pin": "1",
                            "net": "A",
                            "layer": 1,
                            "x": x,
                            "y": 120,
                            "shape": ["RECT", 20, 20],
                            "rotation": 0,
                        }
                    ],
                }
            )
        self.cfg = {
            "pcbId": "p",
            "order": ["A"],
            "grid": 4,
            "rect": [0, 0, 320, 240],
            "hole": 12,
            "diameter": 24,
            "width": 8,
            "clearance": 6,
            "edge": 28,
            "keepouts": [[160, 120, 30]],
        }
        self.d = {"nets": {"A": ["J0.1", "J1.1"]}}

    def test_keepout(self):
        r = outer.plan(self.b, self.d, self.cfg)
        self.assertTrue(r["tracks"])
        for t in r["tracks"]:
            self.assertIn(t["layer"], [1, 2])
            self.assertGreaterEqual(
                outer.LineString(t["points"]).distance(outer.Point(160, 120)), 40
            )

    def test_pair_exclusion(self):
        self.b["diffPairs"] = [{"positiveNet": "A", "negativeNet": "B"}]
        with self.assertRaises(ValueError):
            outer.plan(self.b, self.d, self.cfg)

    def test_split_branch(self):
        a = {"net": "n", "layer": 1, "width": 8}
        ts = outer.split(
            [dict(a, points=[[0, 0], [20, 0]]), dict(a, points=[[10, 0], [10, 20]])]
        )
        outer.alternate(ts, 9)
        self.assertEqual(len(ts), 3)
        self.assertEqual(sorted(t["width"] for t in ts), [8, 8, 9])

    def test_missing_copper(self):
        request = {
            "pcbId": "p",
            "tracks": [
                {"net": "A", "layer": 1, "width": 8, "points": [[40, 120], [280, 120]]}
            ],
            "vias": [],
        }
        after = copy.deepcopy(self.b)
        after["tracks"] = [track("A", 120)]
        self.assertEqual(outer.compare(self.b, request, after), [])
        after["tracks"][0]["endX"] = 279
        self.assertTrue(outer.compare(self.b, request, after))

    def test_layer_intrusion(self):
        with patch("copper.plane", return_value=outer.box(0, 0, 300, 200)):
            cfg = {
                "planes": {"15": "GND"},
                "dielectricMm": [0.127] * 3,
                "toleranceMm": 0.01,
            }
            self.assertTrue(eng.stack(self.b, cfg)["pass"])
            self.b["tracks"] = [track("A", 120, 15)]
            self.assertFalse(eng.stack(self.b, cfg)["pass"])
            self.b["tracks"] = []
            self.b["stackup"]["layers"][1]["thickness"] = 59
            self.assertFalse(eng.stack(self.b, cfg)["pass"])

    def test_pair_and_void(self):
        spec = json.loads((ROOT / "assets/orion-review.json").read_text())[
            "signalPairs"
        ]
        spec[0]["nets"] = ["D+", "D-"]
        self.b["tracks"] = [track("D+", 100), track("D-", 120)]
        with (
            patch("engineering.solve", return_value=([89, 90], 1)),
            patch("copper.plane", return_value=outer.box(0, 0, 300, 200)),
        ):
            self.assertTrue(eng.signal(self.b, spec)["pass"])
            self.b["vias"] = [{"net": "D+", "x": 100, "y": 100, "diameter": 24}]
            self.assertFalse(eng.signal(self.b, spec)["pass"])
        with (
            patch("engineering.solve", return_value=([89, 90], 1)),
            patch("copper.plane", return_value=outer.box(0, 0, 150, 200)),
        ):
            self.assertTrue(eng.signal(self.b, spec)["pairs"][0]["gaps"])

    def test_no_feasible_candidate(self):
        cfg = json.loads((ROOT / "assets/orion-sweep.json").read_text())
        with patch("engineering.solve", return_value=([140, 140], 0)):
            self.assertIsNone(eng.sweep(self.b, cfg)["best"])
