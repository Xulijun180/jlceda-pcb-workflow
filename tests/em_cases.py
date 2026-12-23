"""Run in the simulation venv. Synthetic test matrices only."""
import json, tempfile, sys
from pathlib import Path
from unittest import TestCase, main
import numpy as np
import skrf as rf
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from em_review import review
from mesh_compare import compare

class EM(TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name)
        self.log="Time for 100 iterations with 2000 cells\n"*2
    def fixture(self,name="a",through=.8,active=True):
        root=self.folder/name
        sim=root/"ems/simulation"
        sim.mkdir(parents=True,exist_ok=True)
        data={"ports":[dict(excite=True,impedance=50),dict(excite=active,impedance=50)],"grid":{"test":name},
              "frequency":{"start":1e9,"stop":2e9}}
        (root/"simulation.json").write_text(json.dumps(data))
        for j in range(2 if active else 1):
            header=f"Frequency [MHz], re(S0-{j}), re(S1-{j}), im(S0-{j}), im(S1-{j}), "
            v=[.1,through] if j==0 else [through,.1]
            np.savetxt(sim/f"Sx{j}.csv",[[f,*v,0,0] for f in (1000,2000)],delimiter=",",header=header,comments="")
        if active:
            a=np.repeat(np.eye(2)[:,:,None],2,axis=2)
            b=np.repeat(np.array([[.1,through],[through,.1]])[:,:,None],2,axis=2)
            np.savez(root/"ems/waves.npz",a=a,b=b,f=np.array([1e9,2e9]))
        result=review(root,self.log)
        (root/"result.json").write_text(json.dumps(result))
        return root,result
    def test_reconstruction(self):
        root,r=self.fixture()
        self.assertEqual(r["status"],"computed")
        a=rf.Network(str(root/"ems/results/driven.s2p"))
        self.assertEqual(a.f[-1],2e9)
        self.assertAlmostEqual(abs(a.s[0,1,0]),.8)
    def test_missing_drive(self):
        self.assertEqual(self.fixture(active=False)[1]["status"],"incomplete")
    def test_passivity(self):
        self.assertEqual(self.fixture(through=1.1)[1]["nonpassive_points"],2)
    def test_time_limit(self):
        f,_=self.fixture()
        self.assertEqual(review(f,self.log+"reached before the end-criteria")["status"],"unconverged")
    def test_grid_agreement(self):
        f,_=self.fixture()
        g,_=self.fixture("b",.81)
        self.assertTrue(compare(f,g,.02)["mesh_agreement"])
        self.assertFalse(compare(f,g,.005)["mesh_agreement"])
    def test_mismatch(self):
        f,_=self.fixture()
        g,_=self.fixture("b")
        (g/"loss.json").write_text("{}")
        self.assertRaises(ValueError,compare,f,g,.1)
    def test_no_result(self):
        f,_=self.fixture()
        self.assertEqual(review(f,"")["status"],"incomplete")
if __name__=="__main__":
    main()
