import sys
import unittest
import math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from advanced import candidates, approved, analyze
from field import line_impedance
from copper import path_points
from integrity import audit


class EngineeringTests(unittest.TestCase):
    def test_uniform_permittivity(self):
        z1=line_impedance(20,1,10,1,upper=10,upper_er=1)
        z4=line_impedance(20,1,10,4,upper=10,upper_er=4)
        self.assertAlmostEqual(z1/z4,2,places=5)

    def test_microstrip(self):
        z=line_impedance(20,.01,10,4,n=24)
        # Thin microstrip, W/h=2, er=4. Independent closed-form approximation.
        eff=2.5+1.5/math.sqrt(7)
        ref=120*math.pi/(math.sqrt(eff)*(2+1.393+.667*math.log(2+1.444)))
        self.assertLess(abs(z/ref-1),.04)
        self.assertLess(line_impedance(20,1,10,4,5),line_impedance(20,1,10,4,30))

    def test_arc(self):
        pts=path_points([1,0,"ARC",90,0,1])
        self.assertTrue(all(abs(math.hypot(*p)-10)<1e-6 for p in pts))

    def test_reference(self):
        plane=dict(source="p",net="G",layer=15,fill=True,width=0,
                   paths=[[0,0,"L",10,0,10,10,0,10,0,0]])
        board=dict(nets=["D","G"],stackupConsistent=True,units="mil",copperLayers=[1,15,16,2],
                   outline={"bbox":dict(minX=0,maxX=100,minY=0,maxY=100)},nonLinearNets=[],
                   tracks=[dict(net="D",id="x",layer=1,lineWidth=4,startX=10,startY=50,endX=90,endY=50)],
                   pours=[dict(id="p",layer=15,net="G")],filled=[plane])
        rules=[dict(signal="D",reference="G",layer=1,plane=15,marginMil=3)]
        self.assertTrue(analyze(board,"coverage",rules)["pass"])
        plane["paths"].append([4,4,"L",6,4,6,6,4,6,4,4])
        self.assertFalse(analyze(board,"coverage",rules)["pass"])
        board["filled"]=[]
        self.assertTrue(analyze(board,"coverage",rules)["incomplete"])

    def test_avl(self):
        part=dict(bom="yes",mpn="AAA",manufacturer="X",supplierPart="C0",footprint="f")
        check={"schematic":{"parts":{"R1":part}}}
        policy=candidates(check)
        self.assertFalse(approved(check,policy)["pass"])
        policy["revision"]="TEST"
        policy["items"][0]["status"]="approved"
        self.assertTrue(approved(check,policy)["pass"])
        part["footprint"]="g"
        self.assertFalse(approved(check,policy)["pass"])

    def test_six_layers_256_nets(self):
        nets=[f"N{i}" for i in range(256)]
        ids=[1,15,16,17,18,2]
        board=dict(action="inspect",units="mil",pcbId="synthetic",copperLayers=ids,
                   stackupConsistent=True,nets=nets,vias=[],nonLinearNets=[],
                   tracks=[dict(net=n,id=n,layer=ids[i%6],startX=0,endX=100,
                                startY=i*20,endY=i*20,lineWidth=8) for i,n in enumerate(nets)])
        rules=dict(layerCount=6,nets={n:dict(minWidthMil=8) for n in nets})
        self.assertTrue(audit(board,rules)["pass"])
        board["tracks"][-1]["lineWidth"]=6
        self.assertIn("N255",audit(board,rules)["issues"][0])

    def test_dc_convergence(self):
        from mesh import audit as dc
        layers=[dict(kind="copper",thickness=1,layerId=1,zIndex=1),
                dict(kind="dielectric",thickness=20,layerId=3,zIndex=2),
                dict(kind="copper",thickness=1,layerId=2,zIndex=3)]
        board=dict(stackupConsistent=True,units="mil",copperLayers=[1,2],nets=["A"],
                   stackup=dict(unit="mil",layers=layers),tracks=[],vias=[],nonLinearNets=[],
                   filled=[],pours=[],components=[])
        for i,x in enumerate([0,100]):
            board["components"].append(dict(ref=f"R{i}",pads=[dict(net="A",layer=1,pin="1",x=x,y=0,
                      shape=["RECT",10,10,0],rotation=0,hole=None)]))
        board["tracks"].append(dict(net="A",layer=1,startX=0,endX=100,startY=0,endY=0,lineWidth=10))
        case=dict(net="A",ref="R0.1",terminals={"R1.1":-1},pitchMil=.4,confirmedCopper=True,maxDropMv=10)
        result=dc(board,case)
        self.assertTrue(result["pass"],result)
        self.assertAlmostEqual(result["fine"]["dropMv"],1.72e-8*9.4/25.4e-6*1000,delta=.35)
        board["tracks"][0]["endX"]=60
        self.assertFalse(analyze(board,"mesh",case)["pass"])
