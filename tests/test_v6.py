from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import hashlib, sys, tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import diagnostics, production, jlc


class ReleaseTests(TestCase):
    def setUp(self):
        self.part={'R1':dict(mpn='10K',supplierPart='C1',bom='yes')}
        self.bom={'Designator':'R1','Quantity':'1','Manufacturer Part':'10K',
                  'Supplier Part':'C1','Footprint':'0603'}
        self.pos={'Designator':'R1','Layer':'T','Mid X':'2.54mm','Mid Y':'0mm',
                  'Rotation':'-90','Footprint':'0603'}
        self.board=[dict(ref='R1',x=100,y=0,rotation=270,layer=1)]

    def check(self,bom,pos):
        with patch.object(production,'rows',side_effect=[bom,pos]):
            return production.assembly(Path('.'),self.part,self.board)

    def test_assembly(self):
        self.assertEqual(self.check([self.bom],[self.pos])['positions'],1)

    def test_bad_parts(self):
        for key in self.bom:
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.check([{**self.bom,key:'2'}],[self.pos])

    def test_bad_positions(self):
        for key in self.pos:
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.check([self.bom],[{**self.pos,key:'2mm'}])

    def test_duplicates_and_missing(self):
        for a,b in [(1,0),(0,1),(1,2),(2,1)]:
            with self.assertRaises(ValueError):
                self.check([self.bom]*a,[self.pos]*b)

    def test_route_group(self):
        errors=[dict(obj1=dict(suffix='(SWDIO): e1'),obj2=dict(suffix='(SWO): e2'),
                     explanation=dict(param=dict(minDistance=d))) for d in ['2.9mil','1.6mil','2.9mil']]
        groups=diagnostics.routing(dict(pcb=dict(details=[dict(list=[dict(name='Track to Via',list=errors)])])))
        self.assertEqual((len(groups),groups[0]['count'],groups[0]['minMil']),(1,3,1.6))

    def test_new_settles(self):
        tree=dict(boards=[{}],pages=[{}],pcbs=[{}])
        def read(index,*args):
            index.with_suffix('.esch2').touch()
            index.with_suffix('.epcb2').touch()
            return next(trees)
        trees=iter([{},tree,tree])
        with tempfile.TemporaryDirectory() as d,patch.object(jlc,'session',side_effect=read),patch('time.sleep'):
            self.assertEqual(jlc.new_project(Path(d)/'board')['reads'],3)

    def test_thermal(self):
        def case(pin,temp,w=1):
            return dict(engine='kipi',version='6',status='computed',sha256=dict(input=hashlib.sha256(b'board').hexdigest()),
                        dielectrics=[],case=dict(thermal=dict(sources=[dict(pin=['U1',pin],watts=w)])),
                        coupling=dict(converged=True,history=[dict(drop_v={})]),thermal=dict(max_c=temp))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'board';p.write_bytes(b'board')
            a=case('1',41);b=case('2',74)
            self.assertEqual(diagnostics.thermal(p,[a,b])['spreadC'],33)
            for bad in [a,case('2',74,2),dict(b,sha256={'input':'other'}),dict(b,coupling={'converged':False})]:
                with self.assertRaises(ValueError):
                    diagnostics.thermal(p,[a,bad])

