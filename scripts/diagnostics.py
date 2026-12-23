"""Read-only diagnostics for independent post-route checks and simulation evidence."""
import hashlib
import re
from pathlib import Path


def routing(report):
    groups = {}
    for category in report['pcb']['details']:
        for pair in category.get('list',[]):
            for e in pair.get('list',[]):
                info = e.get('explanation',{}).get('param',{})
                objects = [e.get(key,{}).get('suffix','') for key in ('obj1','obj2')]
                nets = [s.split('):')[0].lstrip('(') for s in objects]
                key = (pair['name'],e.get('layer'),*nets,info.get('shouldBe'))
                group = groups.setdefault(key,dict(type=key[0],layer=key[1],nets=nets,
                    required=key[-1],count=0,objects=[],minMil=None))
                group['count']+=1
                group['objects'].append(objects)
                match = re.fullmatch(r'([0-9.]+)mil',str(info.get('minDistance')))
                if match:
                    d = float(match[1])
                    group['minMil']=d if group['minMil'] is None else min(d,group['minMil'])
    return list(groups.values())


def thermal(board, results):
    """Only compare identical electrical and ambient cases with conserved heat."""
    import math
    digest = hashlib.sha256(Path(board).read_bytes()).hexdigest()
    if len(results)<2:
        raise ValueError('Two or more KiPI runs required')
    rows=[]; cases=[]; sources=[]
    for r in results:
        if not (r['engine']=='kipi' and r['status']=='computed' and r['sha256']['input']==digest
                and r['coupling']['converged'] is True):
            raise ValueError('Mismatched ODB++ or incomplete simulation')
        spec = r['case']
        t = spec['thermal']
        sources.append(sorted((tuple(x['pin']),x['watts']) for x in t['sources']))
        watts = sum(w for _,w in sources[-1])
        cases.append(({k:v for k,v in spec.items() if k not in ('input','thermal')},
                      {k:v for k,v in t.items() if k!='sources'},r['dielectrics'],r['version']))
        peak=r['thermal']['max_c']
        if not math.isfinite(peak) or not math.isfinite(watts) or watts<=0:
            raise ValueError('Invalid power or temperature')
        rows.append(dict(peakCopperC=peak,watts=watts,dropV=r['coupling']['history'][-1]['drop_v']))
    if (any(c!=cases[0] for c in cases) or all(s==sources[0] for s in sources)
            or any(not math.isclose(row['watts'],rows[0]['watts']) for row in rows)):
        raise ValueError('Vary source distribution only, preserving total power')
    temps=[v['peakCopperC'] for v in rows]
    return dict(odbSha256=digest,runs=rows,spreadC=max(temps)-min(temps),
                assumedDielectric=any(x.get('assumed') for x in results[0]['dielectrics']),
                scope='Copper model sensitivity only. Junction temperature and hardware unverified.')


if __name__=='__main__':
    import argparse, jlc
    p=argparse.ArgumentParser()
    p.add_argument('odb')
    p.add_argument('results',nargs='+')
    p.add_argument('--report')
    a=p.parse_args()
    jlc.emit(thermal(a.odb,[jlc.read(x) for x in a.results]),a.report)

