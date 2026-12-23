"""Offline STM32F103 test using Renode's packaged platform and trusted ARM ELF."""
import re,shutil,hashlib,tempfile
from pathlib import Path

def stm32(root,elf,cfg,run,checks):
    head=elf.read_bytes()[:20]
    if head[:6]!=b"\x7fELF\x01\x01" or head[18:20]!=b"\x28\x00":
        raise ValueError("Expected little-endian ARM ELF32")
    count=cfg["steps"]
    address=cfg["sram_address"]
    if type(count)!=int or not 1<=count<=1000000 or type(address)!=int or not (0x20000000<=address<=0x20004ffc and address%4==0):
        raise ValueError("Check steps and SRAM address")
    expected=cfg["uart_ascii"].encode("ascii")
    if not expected or type(cfg["sram_value"])!=int:
        raise ValueError("Supply UART and SRAM assertions")
    platform=root/"renode/platforms/cpus/stm32f103.repl"
    text="\n".join(l for l in platform.read_text().splitlines() if "ApplySVD @https://" not in l)
    # This platform omits F103 APB2ENR. Model that register only, and
    # monitor clock-enable ordering independently of UART/GPIO readback.
    text+="""

apb2enr: Python.PythonPeripheral @ sysbus 0x40021018
    size: 4
    initable: true
    script: '''
if request.IsInit:
    enables = 0
elif request.IsWrite:
    enables = int(request.Value)
    self.InfoLog("JLC_CLOCK " + str(enables))
elif request.IsRead:
    request.Value = enables
'''
"""
    if "://" in text:
        raise ValueError("Unexpected remote dependency")
    Path("f103.repl").write_text(text)
    shutil.copyfile(elf,"firmware.elf")
    work=tempfile.TemporaryDirectory(prefix="jlc-fw-",dir="/tmp")
    staging=Path(work.name)
    for filename in ("f103.repl","firmware.elf"):
        shutil.copyfile(filename,staging/filename)
    script=Path("test.resc")
    script.write_text(f"""mach create
machine LoadPlatformDescription @{staging}/f103.repl
sysbus LoadELF @{staging}/firmware.elf
sysbus.usart1 CreateFileBackend @{staging}/uart.log
sysbus AddWatchpointHook 0x40010804 DoubleWord Write "self.InfoLog('JLC_ACCESS GPIOA')"
sysbus AddWatchpointHook 0x40011010 DoubleWord Write "self.InfoLog('JLC_ACCESS GPIOC')"
sysbus AddWatchpointHook 0x40013804 DoubleWord Write "self.InfoLog('JLC_ACCESS USART1')"
cpu VectorTableOffset 0x08000000
cpu Step {count}
echo "SRAM_READ"
sysbus ReadDoubleWord {address:#x}
quit
""")
    log=run("renode","--disable-gui","--plain","--console",script.resolve())
    checks(log)
    match=re.search(r"SRAM_READ\s+(0x[0-9a-fA-F]+)",log)
    if not match or int(match[1],16)!=cfg["sram_value"]:
        raise ValueError("SRAM readback mismatch")
    actual=(staging/"uart.log").read_bytes()
    Path("uart.log").write_bytes(actual)
    work.cleanup()
    if actual!=expected:
        raise ValueError(f"Unexpected USART1 {actual[:80]!r}")
    warnings=[line for line in log.splitlines() if "[WARNING]" in line]
    masks={"GPIOA":4,"GPIOC":16,"USART1":16384}
    clock=0
    observed=[]
    for kind,v in re.findall(r"JLC_(CLOCK|ACCESS) ([A-Z0-9]+)",log):
        if kind=="CLOCK":
            clock=int(v)
        else:
            if not (clock & masks[v]):
                raise ValueError("APB2 clock not enabled before "+v)
            observed.append(v)
    if not set(cfg.get("required_accesses",[]))<=set(observed):
        raise ValueError("Required peripheral access missing")
    return dict(platform="STM32F103",warnings=warnings,apb2enr=clock,observed=observed,
                clock_scope="APB2ENR register and selected 32-bit writes only",platform_sha256=hashlib.sha256(text.encode()).hexdigest(),
                uart_ascii=actual.decode("ascii"),sram_read=int(match[1],16),steps=count)


