"""OpenDD candidate independence audit. Python 3.10+. No network, writes to stdout only."""
import argparse
import collections
import hashlib
import json
from pathlib import Path
import random
import sqlite3
import sys

K = 5
SEED = 20261230

def make_rows(root, reverse=False):
    root = Path(root).resolve()
    sys.path.insert(0, str(root))
    import mine
    assert Path(mine.__file__).resolve() == root / 'mine.py'
    cfg = json.loads((root/'zones.json').read_text(encoding='utf-8'))
    rules = cfg['rules']
    zone = cfg['sites']['rdb5']
    db = root/'data/holdout/rdb5/trajectories_rdb5_v3.sqlite'
    rows, observed = [], {}
    numbers = list(range(363,393))
    for n in (numbers[::-1] if reverse else numbers):
        name, frames, cls = mine.read_frames(db, 'rdb5_'+str(n))
        events = mine.mine(frames,mine.find_visits(frames,cls,zone,rules['max_frame_gap_s']),rules)
        observed[name] = len(events)
        for e in events:
            peaks = []
            for key in ('first','second'):
                p = e[key+'_speed_drop']
                # Repeated witness means the identical tracked object's 1 s interval, not just a shared car.
                if p and p['drop_mps'] >= rules['speed']['review_drop_mps']:
                    peaks.append([e[key],round(p['start_s']*1e6),round(p['end_s']*1e6)])
            rows.append(dict(rec=name,id=e['id'],a=e['first'],b=e['second'],review=bool(e['merge_review_hit']),peaks=sorted(peaks)))
    rows.sort(key=lambda x:(x['rec'],x['id']))
    old = json.loads((root/'speed_evaluation.json').read_text(encoding='utf-8'))['heldout_rdb5_363_392']
    if (len(observed),len(rows),sum(r['review'] for r in rows),sum(bool(r['peaks']) for r in rows)) != (old['recordings'],old['pairs'],old['merge_review_hits'],old['speed_hits']):
        raise ValueError('Existing cohort baseline does not reproduce')
    return rows,dict(sorted(observed.items()))

def key(r): return (r['rec'],r['id'])

def groups(rows):
    """Connected components of within-recording shared vehicle identity."""
    parent = {}
    def find(x):
        parent.setdefault(x,x)
        while parent[x]!=x:
            parent[x]=parent[parent[x]]
            x=parent[x]
        return x
    for r in rows:
        if r['a']==r['b']: raise ValueError('self-pair')
        aa,bb = find((r['rec'],r['a'])),find((r['rec'],r['b']))
        if aa!=bb: parent[max(aa,bb)]=min(aa,bb)
    if len({key(r) for r in rows}) != len(rows): raise ValueError('duplicate event id within recording')
    return {key(r):find((r['rec'],r['a'])) for r in rows}

def balanced(units):
    """Largest block first, lowest-load fold first. Stable tie breaks, no use of labels."""
    slots=[0]*K; assigned={}
    for unit, keys in sorted(units.items(),key=lambda i:(-len(i[1]),i[0])):
        fold=min(range(K),key=lambda f:(slots[f],f))
        for x in keys: assigned[x]=fold
        slots[fold]+=len(keys)
    return assigned

def compare(rows, seed=SEED):
    ordered = sorted(map(key,rows))
    random.Random(seed).shuffle(ordered)
    naive = {x:i%K for i,x in enumerate(ordered)}
    g=groups(rows)
    units=collections.defaultdict(list); rec=collections.defaultdict(list)
    for x in sorted(g): units[g[x]].append(x);rec[x[0]].append(x)
    return g,{'pair_shuffle':naive,'vehicle_component':balanced(units),'whole_recording':balanced(rec)}

def score(rows, folds):
    uses=collections.defaultdict(set)
    for r in rows:
        for obj in (r['a'],r['b']): uses[(r['rec'],obj)].add(folds[key(r)])
    counts=[0]*K; pos=[0]*K; exposed=[0]*K; recs=collections.defaultdict(set)
    for r in rows:
        k=folds[key(r)]
        counts[k]+=1; pos[k]+=int(r['review'])
        exposed[k]+=int(any(len(uses[(r['rec'],obj)])>1 for obj in (r['a'],r['b'])))
        recs[r['rec']].add(k)
    return dict(test_rows=counts,review_rows=pos,exposed_test_rows=exposed,
                exposed_total=sum(exposed),shared_recording_vehicle_keys=sum(len(fs)>1 for fs in uses.values()),
                split_recordings=sum(len(fs)>1 for fs in recs.values()))

def crosscheck_sql(rows,folds,results):
    db=sqlite3.connect(':memory:')
    db.execute('CREATE TABLE p(r TEXT,i INTEGER,a INTEGER,b INTEGER,f INTEGER)')
    db.executemany('INSERT INTO p VALUES(?,?,?,?,?)',[(r['rec'],r['id'],r['a'],r['b'],folds[key(r)]) for r in rows])
    exposed=db.execute('SELECT count(*) FROM p AS x WHERE EXISTS(SELECT 1 FROM p AS y WHERE x.r=y.r AND x.f<>y.f AND(x.a IN(y.a,y.b) OR x.b IN(y.a,y.b)))').fetchone()[0]
    shared=db.execute('SELECT count(*) FROM (SELECT r,v FROM (SELECT r,a AS v,f FROM p UNION ALL SELECT r,b AS v,f FROM p) GROUP BY r,v HAVING count(DISTINCT f)>1)').fetchone()[0]
    if (exposed,shared)!=(results['exposed_total'],results['shared_recording_vehicle_keys']): raise ValueError('SQL audit disagrees')
    db.close()

def summary(rows,observed):
    g,methods=compare(rows)
    scores={}
    for name,folds in methods.items():
        scores[name]=score(rows,folds);crosscheck_sql(rows,folds,scores[name])
    if scores['vehicle_component']['exposed_total'] or scores['whole_recording']['split_recordings']:
        raise ValueError('Independence control failed')
    witnesses=collections.defaultdict(list)
    for r in rows:
        for peak in r['peaks']: witnesses[(r['rec'],*peak)].append(r['id'])
    duplicates=[dict(rec=p[0],obj=p[1],start_us=p[2],end_us=p[3],events=ids) for p,ids in sorted(witnesses.items()) if len(ids)>1]
    sensitivities=[score(rows,compare(rows,seed)[1]['pair_shuffle'])['exposed_total'] for seed in range(20)]
    stable=[dict(**r,component=g[key(r)][1],folds={n:m[key(r)] for n,m in methods.items()}) for r in rows]
    encoded=json.dumps(stable,separators=(',',':'),sort_keys=True,allow_nan=False).encode()
    return dict(recordings=len(observed),recordings_with_pairs=sum(v>0 for v in observed.values()),pairs=len(rows),
                unique_recording_vehicle_keys=len({(r['rec'],v) for r in rows for v in (r['a'],r['b'])}),
                components=len(set(g.values())),largest_component=max(collections.Counter(g.values()).values()),
                review_rows=sum(r['review'] for r in rows),scores=scores,
                threshold_witness_occurrences=sum(map(len,witnesses.values())),unique_threshold_witnesses=len(witnesses),
                repeated_witnesses=duplicates,naive_exposed_range_seeds_0_to_19=[min(sensitivities),max(sensitivities)],
                assignment_sha256=hashlib.sha256(encoded).hexdigest()),stable

def tests():
    def r(c,i,a,b): return dict(rec=c,id=i,a=a,b=b,peaks=[],review=False)
    rows=[r('A',1,1,2),r('A',2,2,3),r('A',3,3,4),r('A',4,9,10),r('B',1,1,2)]
    g,methods=compare(rows)
    assert g['A',1]==g['A',3] and g['A',1]!=g['B',1] and g['A',1]!=g['A',4]
    untouched=compare(list(reversed(rows)))
    assert (g,methods)==untouched
    for name,folds in methods.items():
        s=score(rows,folds);crosscheck_sql(rows,folds,s)
        if name!='pair_shuffle': assert s['exposed_total']==0
    folds=methods['vehicle_component'].copy();folds['A',2]=(folds['A',1]+1)%K
    s=score(rows,folds);crosscheck_sql(rows,folds,s)
    assert s['exposed_total']==3 and s['shared_recording_vehicle_keys']==2
    for bad in ([rows[0],rows[0]],[r('A',1,1,1)]):
        try: groups(bad)
        except ValueError: continue
        raise AssertionError('bad rows accepted')
    print('PASS: transitive groups; separated recording IDs; independent components; permutations; SQL oracle; cross-fold mutation; duplicate key; self-pair')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repo',type=Path)
    p.add_argument('--reverse',action='store_true');p.add_argument('--rows',action='store_true');p.add_argument('--test',action='store_true')
    args=p.parse_args()
    if args.test: tests();return
    if args.repo is None:p.error('--repo required')
    rows,observed=make_rows(args.repo,args.reverse)
    s,report=summary(rows,observed)
    print(json.dumps(dict(summary=s,rows=report,events_per_recording=observed) if args.rows else s,sort_keys=True,allow_nan=False))
if __name__=='__main__': main()

