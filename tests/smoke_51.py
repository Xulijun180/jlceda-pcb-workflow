"""Extended offline tests. Usage python -B tests/smoke_51.py NEW_DIR [--odb verified-test-coupon.tgz]."""
import argparse,json,sys,subprocess,shutil
from pathlib import Path
s=Path(__file__).resolve().parents[1]
a=s/"assets/sim"
p=argparse.ArgumentParser()
p.add_argument("out",type=Path)
p.add_argument("--odb",type=Path,help="six-layer TEST_A/TEST_B regression board only")
args=p.parse_args()
out=args.out.resolve()
out.mkdir(parents=True)
results={}
def run(name,cfg=None,expected=0):
    f=a/(name+".json")
    if cfg is not None:
        f=out/(name+".json")
        f.write_text(json.dumps(cfg))
    ret=subprocess.run([sys.executable,"-B",s/"scripts/sim.py",f,"--out",out/name,"--strict"],stdout=subprocess.DEVNULL)
    if ret.returncode!=expected:raise ValueError(f"{name} unexpected exit {ret.returncode}")
    r=json.loads((out/name/"result.json").read_text())
    results[name]=r
    return r
for name in ("dc-model","ac-model","tran-model","diode"):
    run(name)
gcc=shutil.which("arm-none-eabi-gcc")
if not gcc: raise RuntimeError("ARM GNU toolchain required for STM32 fixture")
subprocess.run([gcc,"-nostdlib","-mcpu=cortex-m3","-mthumb","-T",a/"stm32.ld",a/"stm32.S","-o",out/"stm32.elf"],check=True)
config=dict(engine="stm32",input="stm32.elf",steps=23,sram_address=0x20000000,sram_value=8192,uart_ascii="OK",
            required_accesses=["GPIOA","GPIOC","USART1"])
fw=run("firmware",config)
if fw["warnings"] or fw["apb2enr"]!=0x4015:raise ValueError("Recheck MCU platform coverage")
# A matching UART string must not conceal a missing USART clock enable.
(out/"bad.S").write_text((a/"stm32.S").read_text().replace("=0x4015","=0x0015"))
subprocess.run([gcc,"-nostdlib","-mcpu=cortex-m3","-mthumb","-T",a/"stm32.ld",out/"bad.S","-o",out/"bad.elf"],check=True)
(out/"bad.json").write_text(json.dumps(dict(config,input="bad.elf")))
bad=subprocess.run([sys.executable,"-B",s/"scripts/sim.py",out/"bad.json","--out",out/"missing-clock"],capture_output=True)
if not bad.returncode or "APB2 clock not enabled before USART1" not in (out/"missing-clock/run.log").read_text():
    raise ValueError("Clock regression was not caught")
results["missing_clock_rejected"]=True
if args.odb:
    shutil.copyfile(args.odb,out/"board.tgz")
    j=dict(engine="kipi", input="board.tgz",dc=dict(source=["R1","1"],load=["R2","1"],net="TEST_A",volts=3.3,amps=.1,edge_mm=.1),
           thermal=dict(ambient_c=25,airflow_m_s=0,grid_mm=.25,sources=[dict(pin=["R1","1"],watts=.1)]),
           coupling=dict(max_iterations=12,tolerance_c=.005))
    r=run("coupled",j,3)
    c=r["coupling"]
    if not c["converged"] or not c["history"][0]["loss_w"]<c["loss_w"] or not any(d["assumed"] for d in r["dielectrics"]):
        raise ValueError("Check electrothermal feedback or material assumptions")
    j["coupling"]["max_iterations"]=1
    if run("limit",j,3)["status"]!="unconverged":raise ValueError("Expected limit rejection")
(out/"verified.json").write_text(json.dumps(results,indent=2))
print("Validated",list(results))

