import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from optimize import optimize


class LayoutTest(unittest.TestCase):
    def setUp(self):
        def part(ref, y):
            return dict(ref=ref, x=50, y=y, layer=1, rotation=0, locked=False,
                        bbox=dict(minX=45, minY=y-5, maxX=55, maxY=y+5),
                        pads=[dict(pin="1", x=50, y=y, net="A")])
        self.board = dict(pcbId="board", units="mil", action="inspect", nets=["A", "B"],
                          components=[part("U1", 20), part("C1", 80)], tracks=[{}], vias=[], pours=[])
        self.rules = dict(pcbId="board", box=[0, 0, 100, 100], gap=5, margin=1,
                          movable=["C1"], step=5, iterations=15,
                          routing=[dict(mode="manual", nets=["B"]), dict(mode="auto", nets=["A"])])

    def test_optimizes_without_writing(self):
        r = optimize(self.board, self.rules)
        self.assertTrue(r["pass"])
        self.assertEqual((r["before"]["weightedHPWL"], r["after"]["weightedHPWL"]), (60, 15))
        self.assertTrue(r["warnings"])
        self.assertFalse(r["plan"]["write"])
        self.assertEqual(r["plan"]["baseline"], [
            dict(ref="U1", x=50, y=20, rotation=0, layer=1, locked=False),
            dict(ref="C1", x=50, y=80, rotation=0, layer=1, locked=False)])
        self.assertEqual([p["ref"] for p in r["plan"]["placements"]], ["C1"])
        self.assertEqual(self.board["components"][1]["y"], 80)
        self.assertNotIn("request", r["routing"][0])
        self.assertFalse(r["routing"][1]["request"]["write"])

    def test_impossible_and_invalid(self):
        for settings in (dict(keepouts=[[0, 0, 100, 100]]),
                         dict(distances=[dict(a="U1.1", b="C1.1", max=10)])):
            r = optimize(self.board, dict(self.rules, **settings))
            self.assertFalse(r["pass"])
            self.assertIsNone(r["plan"])
            self.assertEqual(r["routing"], [])
        for settings in (dict(pcbId="wrong"), dict(movable=["X"]), dict(step=0),
                         dict(routing=self.rules["routing"]*2), dict(net_weights={"X": 5}),
                         dict(rotate=["U1"]), dict(iterations=0), dict(typo=True)):
            with self.assertRaises(ValueError):
                optimize(self.board, dict(self.rules, **settings))
        self.board["components"][1]["locked"] = True
        with self.assertRaises(ValueError):
            optimize(self.board, self.rules)

    def test_rotation_and_constraints(self):
        self.board["components"][1]["pads"][0]["y"] += 4
        self.rules.update(rotate=["C1"], distances=[dict(a="U1.1", b="C1.1", max=12)])
        r = optimize(self.board, self.rules)
        self.assertTrue(r["pass"])
        self.assertEqual(r["after"]["weightedHPWL"], 11)
        self.assertEqual(r["plan"]["placements"][0]["rotation"], 180)
        self.board["components"][1]["pads"] *= 2
        with self.assertRaises(ValueError):
            optimize(self.board, self.rules)

    def test_keepout_and_no_move(self):
        r = optimize(self.board, dict(self.rules, keepouts=[[0, 40, 100, 50]]))
        self.assertTrue(r["pass"])
        self.assertEqual(r["plan"]["placements"][0]["y"], 60)
        r = optimize(self.board, dict(self.rules, net_weights={"A": 0}))
        self.assertIsNone(r["plan"])

    def test_measured_outline_and_curves(self):
        self.board.update(tracks=[], nonLinearNets=["A"],
                          outline={"bbox":dict(minX=0, minY=0, maxX=100, maxY=100)})
        with self.assertRaises(ValueError):
            optimize(self.board, dict(self.rules, box=[0, 0, 101, 100]))
        r = optimize(self.board, self.rules)
        self.assertTrue(any("Existing copper" in msg for msg in r["warnings"]))


if __name__ == "__main__":
    unittest.main()
