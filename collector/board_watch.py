"""Refresh known Bengaluru hiring boards without waiting for homepage crawls."""
import csv
import io
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from .core import CITY, uid
from .shared_sources import norm, CONORS, BOARD_HOSTS

SUPPORTED = set(BOARD_HOSTS) | {'recruitee', 'pinpoint', 'lever_eu'}


def collect(reader, companies, body, descriptors, now, previous=None, budget=100):
    state = dict(previous or {})
    targets = state.setdefault('targets', {})
    # The feed identifies employers with real Bengaluru roles at any seniority;
    # monitor their complete boards for new internships directly.
    local_names = {r.get('company') for r in csv.DictReader(io.StringIO(body or '')) if r.get('company') and CITY.search(r.get('locations') or '')}
    for c in descriptors or []:
        kind, slug = c.get('platform'), c.get('slug')
        if c.get('name') not in local_names or kind not in SUPPORTED or not isinstance(slug, str) or not re.fullmatch(r'[\w-]{1,100}', slug):
            continue
        host = BOARD_HOSTS.get(kind)
        url = f'https://{host}/{slug}' if host else f'https://{slug}.{"pinpointhq" if kind == "pinpoint" else "recruitee"}.com'
        key = f'{kind}:{slug}'.casefold()
        targets.setdefault(key, {'company':c['name'], 'board':{'kind':kind, 'slug':slug, 'url':url,
                                'registry_lead':True, 'evidence_url':CONORS, 'registry_license':'MIT'}})
    for c in companies:
        if c.get('excluded') or c.get('feed_only'):
            continue
        for b in c.get('boards', []):
            if b['kind'] in SUPPORTED:
                key = f"{b['kind']}:{b['slug']}".casefold()
                targets[key] = {**targets.get(key, {}), 'company':c['name'], 'company_id':c['id'], 'board':b}
    by_id = {c['id']:c for c in companies}
    by_name = {}
    for c in companies:
        by_name.setdefault(norm(c['name']), []).append(c)
    selected = sorted(targets.items(), key=lambda item:(item[1].get('checked_at',''),item[0]))[:budget]
    found, complete, additions, failures = [], set(), {}, []
    successful = 0

    def check(key, target):
        candidates = by_name.get(norm(target['company']), [])
        c = by_id.get(target.get('company_id')) or (candidates[0] if len(candidates)==1 else None)
        if c and c.get('excluded'):
            raise ValueError('Employer excluded')
        if not c:
            c = {'id':uid('conors-company', norm(target['company'])), 'name':target['company'],
                 'website':target['board']['url'], 'feed_only':True, 'crawl_status':'board only',
                 'discovery_source':'Live board watch · employer website unresolved', 'discovery_url':CONORS}
        time.sleep(.3)
        jobs, _, source, total = reader(target['board'], c)
        for j in jobs:
            if c.get('feed_only'):
                j['emails'] = [] # ATS host is not a verified company contact domain.
        return c, jobs, source, total

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(check,k,t):(k,t) for k,t in selected}
        for finished,future in enumerate(as_completed(futures),1):
            key,target=futures[future]
            target['checked_at']=now
            try:
                c,jobs,source,total=future.result()
                successful+=1
                target.update(last_success=now,total_roles=total,matching_roles=len(jobs))
                target.pop('error',None)
                found.extend(jobs)
                complete.add((c['id'],source))
                if jobs and c['id'] not in by_id:
                    additions[c['id']]=c
            except Exception as e:
                target['error']=str(e)[:180]
                failures.append({'board':key,'error':str(e)[:180]})
            if finished % 10 == 0 or finished == len(selected):
                print(f'Board watch: {finished}/{len(selected)} checked, {successful} reached, {len(found)} matching observations',flush=True)
    companies.extend(additions.values())
    report={'name':'Live Bengaluru hiring-board watch','url':CONORS,'license':'MIT registry; live employer postings',
            'status':'ok' if successful else 'failed','targets':len(targets),'boards_checked':len(selected),
            'boards_reached':successful,'accepted':len(found),'failures':failures,
            'note':'Direct board refresh, independent of the slower company website schedule. A new discovery can have an older posting date.'}
    return found,complete,state,report
