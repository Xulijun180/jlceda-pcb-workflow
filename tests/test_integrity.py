import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from integrity import audit


class IntegrityTest(unittest.TestCase):
    def setUp(self):
        layers = [1, 15, 16, 2]
        self.board = dict(
            action="inspect", units="mil", pcbId="b", copperLayers=layers,
            nets=["D+", "D-", "GND"], netLengths={"D+": 120, "D-": 124},
            diffPairs={"pair": dict(name="USB", positiveNet="D+", negativeNet="D-")},
            equalGroups=[dict(name="MATCH", nets=["D-", "D+"])],
            stackup=dict(unit="mil", totalThickness=63, layers=[
                dict(kind="copper", layerId=n, thickness=1.38 if n in (1, 2) else .69) for n in layers]),
            nonLinearNets=[],
            tracks=[dict(id="t", net="D+", layer=15, startX=0, startY=50, endX=100, endY=50, lineWidth=8)],
            vias=[dict(id="via", net="D+", viaType=0, x=100, y=50),
                  dict(id="g", net="GND", viaType=0, x=106, y=58)])

    def check(self, ok, **rules):
        result = audit(self.board, rules)
        self.assertEqual(result["pass"], ok, result)
        self.assertEqual(bool(result["issues"]), not ok)
        return result

    def test_thickness(self):
        for i, layer in enumerate(self.board["stackup"]["layers"]):
            layer["zIndex"] = i
        self.board["stackup"]["layers"].reverse()
        self.check(True, layerCount=4, thicknessMm=[1.5, 1.7], minCopperUm={"15": 17, "2": 34})
        self.check(False, layerCount=2)
        self.board["stackupConsistent"] = False
        self.assertTrue(self.check(False, layerCount=4)["incomplete"])
        self.board["stackupConsistent"] = True
        self.check(False, minCopperUm={"15": 35})
        self.check(False, thicknessMm=[1.65, 1.75])
        self.board["stackup"]["unit"] = "unknown"
        self.assertTrue(self.check(False, minCopperUm={"2": 17})["incomplete"])

    def test_length_and_membership(self):
        group = dict(nets=["D+", "D-"], maxSkewMil=4)
        self.check(True, diffPairs=[dict(group, name="USB")], equalGroups=[dict(group, name="MATCH")])
        self.check(False, diffPairs=[dict(group, name="USB", nets=["D-", "D+"])])
        self.check(False, equalGroups=[dict(group, name="OTHER")])
        self.check(False, diffPairs=[dict(group, maxSkewMil=3)])
        for length in (0, None, float("nan"), True):
            self.board["netLengths"]["D+"] = length
            self.assertTrue(self.check(False, equalGroups=[group])["incomplete"])

    def test_trace(self):
        self.check(True, nets={"D+": dict(minWidthMil=8, maxLengthMil=120, maxVias=1, allowedLayers=[15])})
        for rule in (dict(maxVias=0), dict(allowedLayers=[1]), dict(minWidthMil=9),
                     dict(maxLengthMil=110), dict(maxWidthMil=7), dict(fakeWidth=10)):
            self.check(False, nets={"D+": rule})
        self.board["nonLinearNets"] = ["D+"]
        self.assertTrue(self.check(False, nets={"D+": dict(minWidthMil=8)})["incomplete"])

    def test_void(self):
        rule = dict(net="D+", signalLayer=15, referenceLayer=16, box=[25, 55, 75, 80])
        self.check(True, voids=[rule])
        self.check(False, voids=[dict(rule, marginMil=1)])
        self.check(False, voids=[dict(rule, box=[25, 49, 75, 51])])
        self.check(False, voids=[dict(rule, box=[25, 49, 24, 51])])
        self.check(True, voids=[dict(rule, box=[110, 40, 120, 51])])

    def test_return(self):
        rule = dict(net="D+", returnNet="GND", radiusMil=10)
        self.check(True, returns=[rule])
        self.check(False, returns=[dict(rule, radiusMil=9.99)])
        self.board["vias"][-1]["viaType"] = 1
        self.check(False, returns=[rule])
        self.board["vias"][-1].update(viaType=0, x=100, y=50)
        self.check(False, returns=[rule])

    def test_empty(self):
        self.check(False)
        self.check(False, nets={})
        self.check(False, returns=[])
        self.check(False, nets={"absent": {"maxVias": 0}})
        del self.board["tracks"]
        self.assertTrue(self.check(False, layerCount=4)["incomplete"])


if __name__ == "__main__":
    unittest.main()
