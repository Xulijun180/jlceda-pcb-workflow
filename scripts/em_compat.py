"""Process-local compatibility for Jammy's openEMS bindings and gerber2ems."""
import sys, enum, typing
from pathlib import Path
import numpy as np
if sys.version_info < (3,11):
    from typing_extensions import Self
    typing.Self = Self
    class StrEnum(str, enum.Enum):
        def _generate_next_value_(name, start, count, last_values):
            return name.lower()
        __str__ = str.__str__
    enum.StrEnum = StrEnum
for k, v in {"float":float, "complex":complex, "int":int}.items():
    if k not in vars(np):
        setattr(np,k,v)
sys.path.insert(0,str(Path.home()/".local/share/jlc-sim5/gerber2ems/src"))
import gerber2ems.main as app
from gerber2ems.simulation import Simulation
from gerber2ems.constants import GEOMETRY_FILE
import CSXCAD
import xml.etree.ElementTree as ET
import tempfile
import json, math

# Preserve the incident waves on *all* ports. A non-ideal termination
# can reflect a wave back toward the measured device.
original_calc=app.Postprocesor.calculate_sparams
def save_waves(self):
    original_calc(self)
    if all(p.excite for p in app.cfg.all_ports):
        np.savez("ems/waves.npz",a=np.asarray(self.incident),b=np.asarray(self.reflected),
                 f=np.asarray(self.frequencies))
app.Postprocesor.calculate_sparams=save_waves

# Geometry XML contains no FDTD boundaries. Restore them on every fresh solver.
def run_with_boundary(self,index):
    import os
    from gerber2ems.constants import SIMULATION_DIR
    self.fdtd.SetBoundaryCond(["PML_4"]*6)
    self.fdtd.SetOverSampling(app.cfg.arguments.oversampling)
    original_dir=Path.cwd()
    try:
        self.fdtd.Run(str(SIMULATION_DIR/str(index)),numThreads=4)
    finally:
        os.chdir(original_dir)
Simulation.run=run_with_boundary

# Keep all four absorber cells outside the original geometry on each face.
old_grid=Simulation.add_grid
def padded_grid(self):
    old_grid(self)
    for axis in range(3):
        lines=self.grid.GetLines(axis,do_sort=True)
        for k in range(1,5):
            self.grid.AddLine(axis,float(lines[0]-k*(lines[1]-lines[0])))
            self.grid.AddLine(axis,float(lines[-1]+k*(lines[-1]-lines[-2])))
Simulation.add_grid=padded_grid

def dielectric_loss(tree):
    config=Path("loss.json")
    if not config.exists():
        return
    ref=json.loads(config.read_text())["reference_hz"]
    layers=json.loads(Path("fab/stackup.json").read_text())["layers"]
    layers=[l for l in layers if l["type"].lower() in ("core","prepreg")]
    media=[p for p in tree.iter("Material") if p.get("Name","").startswith("Substrate_")]
    if not media or len(media)!=len(layers) or not math.isfinite(ref) or ref<=0:
        raise ValueError("Confirm dielectric stack and reference frequency")
    for m in media:
        layer=layers[int(m.get("Name").split("_")[-1])]
        p=m.find("Property")
        er=float(p.get("Epsilon").split(",")[0])
        tan=layer["lossTangent"]
        if not math.isclose(er,layer["epsilon"],rel_tol=1e-5) or not 0<=tan<1:
            raise ValueError("Dielectric mismatch")
        k=2*math.pi*ref*8.8541878128e-12*er*tan
        p.set("Kappa",",".join([str(k)]*3))
        print("Dielectric",m.get("Name"),"reference Hz",ref,"S/m",k,flush=True)

if not hasattr(CSXCAD.ContinuousStructure,"DeleteProperty"):
    save_csx=Simulation.save_geometry
    def save_geometry(self):
        save_csx(self)
        # CSXCAD 0.6.2 serializes unset port reactances as "nan" but
        # rejects those tokens on read. Preserve R and omit only unset C/L.
        tree=ET.parse(GEOMETRY_FILE)
        dielectric_loss(tree)
        for e in tree.iter("LumpedElement"):
            if e.get("Name","").startswith("port_resist_"):
                for key in ("C","L"):
                    if e.get(key,"").lower()=="nan":
                        del e.attrib[key]
        tree.write(GEOMETRY_FILE,encoding="utf-8",xml_declaration=True)
    Simulation.save_geometry=save_geometry
    from openEMS.ports import MSLPort
    calc_msl=MSLPort.CalcPort
    def frequency_only(self,*args,**kwargs):
        # 0.0.35 MSLPort reads only frequency data, yet requests nonexistent
        # time vectors for a Python float. Use its frequency-vector API.
        if type(kwargs.get("ref_impedance")) is float:
            kwargs["ref_impedance"]=np.full_like(args[1],kwargs["ref_impedance"],dtype=float)
        return calc_msl(self,*args,**kwargs)
    MSLPort.CalcPort=frequency_only
    def reset_ports(self):
        self.ports=[]
        if not any(p.GetName().startswith("port_") for p in self.csx.GetAllProperties()):
            return
        # Jammy lacks DeleteProperty. Rebuild a separate reader after FDTD
        # has finished, keeping the solved geometry and raw probes intact.
        tree=ET.parse(GEOMETRY_FILE)
        props=tree.find("Properties")
        for prop in list(props):
            if prop.get("Name","").startswith("port_"):
                props.remove(prop)
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"readback.xml"
            tree.write(f,encoding="utf-8",xml_declaration=True)
            reader=Simulation(f)
            self.__dict__.update(reader.__dict__)
    Simulation.clear_ports=reset_ports

if "--read-probes" in sys.argv:
    # Explicit postprocessing of an existing completed time-domain job.
    sys.argv.remove("--read-probes")
    sys.argv.extend(["-p"])
    def readback():
        cfg=app.cfg
        app.importer.import_stackup()
        if any(p.position is None and p.pad is None for p in cfg.all_ports):
            app.importer.import_port_positions()
        sim=Simulation(GEOMETRY_FILE)
        sim.add_ports()
        freq=np.linspace(cfg.frequency.start,cfg.frequency.stop,1001)
        post=app.Postprocesor(freq,len(cfg.all_ports))
        for j,p in enumerate(cfg.all_ports):
            if p.excite:
                refl,inc=sim.get_port_parameters(j,freq)
                for i in range(len(cfg.all_ports)):
                    post.add_port_data(i,j,inc[i],refl[i])
        post.calculate_sparams()
        post.sparam_to_file()
        original()
    original=app.postprocess
    app.postprocess=readback
app.main()

