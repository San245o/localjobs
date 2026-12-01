"""Run only the shared feeds and direct hiring-board checks, then preserve history."""
from datetime import datetime, timezone
from .core import merge_jobs, archive_invalid_html_jobs
from .run import DATA, SETTINGS, fetch, read_json, save_json, ats_jobs
from .shared_sources import collect


def main():
    now=datetime.now(timezone.utc).isoformat()
    DATA.mkdir(parents=True,exist_ok=True)
    previous=read_json(DATA/'jobs.json',{'jobs':[]})
    companies=read_json(DATA/'companies.json',{'companies':[]})['companies']
    incoming,report=collect(fetch,companies,now,SETTINGS,board_reader=lambda b,c: ats_jobs(b,c,local_only=True),
                            watch_state=read_json(DATA/'board_watch.json',{}))
    state=report.pop('_watch_state',{})
    complete={tuple(x) for x in report.pop('_watch_complete',[])}
    watch=next((s for s in report['sources'] if s['name']=='Live Bengaluru hiring-board watch'),{})
    if not watch.get('boards_reached') and not incoming:
        save_json(DATA/'fast_watch_health.json',report)
        raise RuntimeError('No live board or shared feed reachable; existing job data preserved')
    merged,new_ids,reopened=merge_jobs(previous['jobs'],incoming,complete,now)
    archive_invalid_html_jobs(merged,now)
    report.update(new_jobs=len(new_ids),reopened_jobs=len(reopened))
    save_json(DATA/'jobs.json',{'schema_version':1,'generated_at':now,'jobs':merged,
                              'latest_new_ids':new_ids,'latest_reopened_ids':reopened})
    save_json(DATA/'companies.json',{'generated_at':now,'companies':companies})
    save_json(DATA/'board_watch.json',state)
    save_json(DATA/'shared_sources.json',report)
    save_json(DATA/'fast_watch_health.json',report)
    health=read_json(DATA/'health.json',{})
    health.update(job_refresh_at=now,shared_sources=report,fast_watch=report)
    save_json(DATA/'health.json',health)
    print(f"Direct board watch: {watch.get('boards_reached',0)}/{watch.get('boards_checked',0)} boards reached; "
          f"{len(incoming)} matching observations; {len(new_ids)} newly discovered roles. Posting dates remain separate.")


if __name__=='__main__':
    main()
