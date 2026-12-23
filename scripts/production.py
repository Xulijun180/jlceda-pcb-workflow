"""Strict local checks for JLC default English exports. Does not alter source files."""
from pathlib import Path
import hashlib, math, re, subprocess, zipfile
from xml.etree import ElementTree as ET


def require(ok, message):
    if not ok:
        raise ValueError(message)


def rows(path):
    with zipfile.ZipFile(path) as z:
        def xml(name):
            require(z.getinfo(name).file_size < 32000000, "Oversize worksheet")
            return ET.fromstring(z.read(name))
        strings = [''.join(i.itertext()) for i in xml('xl/sharedStrings.xml')]
        header = None
        for row in xml('xl/worksheets/sheet1.xml').find('{*}sheetData'):
            cells = {}
            for c in row:
                col = re.fullmatch(r'([A-Z]+)\d+', c.attrib['r'])[1]
                value = c.findtext('{*}v', '')
                require(c.find('{*}f') is None and col not in cells, 'Unexpected formula or duplicate cell')
                cells[col] = (strings[int(value)] if c.get('t') == 's' else value).strip()
            if not any(cells.values()):
                continue
            if header is None:
                header = cells
                require(len(set(header.values())) == len(header), 'Duplicate column')
            else:
                yield {name:cells.get(col,'') for col,name in header.items()}


def assembly(folder, parts, components):
    expected = {k:v for k,v in parts.items() if v['bom']=='yes'}
    placements = {c['ref']:c for c in components}
    require(len(placements)==len(components) and set(placements)==set(parts), 'PCB reference mismatch')
    seen = {}
    for row in rows(folder/'BOM.xlsx'):
        refs = [s.strip() for s in row['Designator'].split(',')]
        require(len(refs)==int(row['Quantity']), 'BOM quantity mismatch '+str(refs))
        for ref in refs:
            require(ref in expected and ref not in seen, 'Unexpected/duplicate BOM '+ref)
            p = expected[ref]
            for key,col in [('mpn','Manufacturer Part'),('supplierPart','Supplier Part')]:
                require(p.get(key) and p[key]==row[col], 'BOM '+col+' mismatch or missing '+ref)
            seen[ref] = row['Footprint']
    require(seen.keys()==expected.keys() and seen, 'BOM missing '+str(expected.keys()-seen.keys()))
    done = set()
    for row in rows(folder/'Positions.xlsx'):
        ref = row['Designator']
        require(ref in placements and ref not in done, 'Unexpected/duplicate placement '+ref)
        p = placements[ref]
        require(row['Layer']=={1:'T',2:'B'}[p['layer']], 'Side mismatch '+ref)
        if ref in seen:
            require(seen[ref] and row['Footprint']==seen[ref], 'Footprint mismatch '+ref)
        for axis in 'XY':
            val = row['Mid '+axis]
            require(val.endswith('mm') and abs(float(val[:-2])-p[axis.lower()]*0.0254)<=0.002,
                    'Position mismatch '+ref+' '+axis)
        require(abs(math.remainder(float(row['Rotation'])-p['rotation'],360))<=0.01,'Rotation mismatch '+ref)
        done.add(ref)
    require(done==placements.keys(), 'Missing placements '+str(placements.keys()-done))
    return dict(bomRefs=len(seen),positions=len(done))


def artwork(folder, bbox):
    """Rasterize on a shared coordinate frame. Report intersections, never edit artwork."""
    from PIL import Image, ImageChops
    dpi = 2000
    dest = folder/'cam-review'
    dest.mkdir()
    origin = [math.floor(bbox['min'+k])-20 for k in 'XY']
    size = [math.ceil((bbox['max'+k]-o+20)*dpi/1000) for k,o in zip('XY',origin)]
    require(min(size)>0 and math.prod(size)<=64000000, 'Invalid/oversize CAM window')
    sides = []
    with zipfile.ZipFile(folder/'Gerber.zip') as z:
        for side in ('T','B'):
            for kind in ('O','S'):
                ext = 'G'+side+kind
                names = [n for n in z.namelist() if n.upper().endswith('.'+ext)]
                require(len(names)==1 and 0<z.getinfo(names[0]).file_size<64000000,'Missing/ambiguous '+ext)
                (dest/ext).write_bytes(z.read(names[0]))
            sides.append(side)
    # Pass only fixed filenames to the shell, with the working directory inherited from Windows.
    cmd = ['bash','-ec','''for f in GTO GTS GBO GBS; do
gerbv -x png -D 2000 -O "$1" -B 0 -W "$2" -b "#000000" -f "#ffffff" -o "$f.png" "$f"
done''','render','x'.join(str(x/1000) for x in origin),'x'.join((str(x/dpi) for x in size))]
    import os
    if os.name=='nt':
        cmd = ['wsl.exe','-d','Ubuntu-22.04','--exec']+cmd
    run = subprocess.run(cmd,cwd=dest,capture_output=True,timeout=150)
    (dest/'gerbv.log').write_bytes(run.stdout+run.stderr)
    require(run.returncode==0, 'gerbv failed, inspect cam-review/gerbv.log')
    results = {}
    for side in sides:
        def layer(kind):
            with Image.open(dest/('G'+side+kind+'.png')) as im:
                require(list(im.size)==size,'Unexpected CAM window')
                return im.convert('L').point(lambda v:255 if v>=128 else 0)
        silk, mask = layer('O'),layer('S')
        require(mask.getbbox() or side=='B','Blank top mask, verify origin')
        require(silk.getbbox() or side=='B','Blank top silk, verify origin')
        hits = ImageChops.multiply(silk,mask)
        Image.merge('RGB',(ImageChops.lighter(silk,hits),ImageChops.subtract(silk,hits),
                           ImageChops.subtract(mask,hits))).save(dest/(side+'-overlay.png'))
        results[side] = dict(overlapPixels=hits.histogram()[255],boundsPx=hits.getbbox(),
                             silkPixels=silk.histogram()[255],maskPixels=mask.histogram()[255])
    return dict(dpi=dpi,originMil=origin,sides=results)


def verify(folder, report, board):
    for f in report['files']:
        require(hashlib.sha256((folder/f['name']).read_bytes()).hexdigest()==f['sha256'],'File changed '+f['name'])
    summary = assembly(folder,report['pcb']['parts'],board['components'])
    summary['cam'] = artwork(folder,board['outline']['bbox'])
    summary['pass'] = all(not v['overlapPixels'] for v in summary['cam']['sides'].values())
    return summary

