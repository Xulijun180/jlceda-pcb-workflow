import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import jlc


class GateTests(unittest.TestCase):
    def setUp(self):
        self.board=dict(action="inspect",units="mil",pcbId="b",copperLayers=[1,2],
                        stackupConsistent=True,nets=[],tracks=[],vias=[])
        self.check={"pass":True,"issues":[],"pcbId":"b","pcb":{},"schematic":{}}
        self.profile={"pcbId":"b","integrity":{"layerCount":2}}
        self.args={"action":"export","pcbId":"b"}

    def run_gate(self, responses):
        with patch.object(jlc,"invoke",side_effect=responses) as fn:
            result=jlc.review_session("session","code",self.args,10,self.profile)
            return result, [call.args[2]["action"] for call in fn.call_args_list]

    def test_fresh_before_export(self):
        r, calls=self.run_gate([self.check,self.board,self.board,self.check])
        self.assertTrue(r["pass"])
        self.assertEqual(calls,["check","inspect","inspect","export"])

    def test_wrong_layer_count_blocks(self):
        self.profile["integrity"]["layerCount"]=4
        r, calls=self.run_gate([self.check,self.board])
        self.assertFalse(r["pass"])
        self.assertNotIn("export",calls)

    def test_change_blocks(self):
        r,calls=self.run_gate([self.check,self.board,dict(self.board,nets=["changed"])])
        self.assertFalse(r["pass"])
        self.assertNotIn("export",calls)

    def test_unknown_profile_rejected(self):
        self.profile["integrty"]={}
        with self.assertRaises(ValueError):
            self.run_gate([self.check,self.board])

    def test_incomplete_dc_blocks(self):
        self.profile["loads"]={"pcbId":"b"}
        r,calls=self.run_gate([self.check,self.board])
        self.assertFalse(r["pass"])
        self.assertNotIn("export",calls)
        self.assertTrue(r["review"]["reviews"]["dc"]["incomplete"])
