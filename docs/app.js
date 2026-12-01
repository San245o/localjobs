'use strict';
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const KEY = 'localjobs.progress.v1';
let jobs = [], companies = [], health = {}, progress = {}, view = 'all', filters = new Set(['open','recent']), limit = 30;
let filtered = [], storageOK = true;
let oss = {repositories:[],errors:[]};
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const safeURL = u => { try {const p = new URL(u);return ['http:', 'https:'].includes(p.protocol) ? p.href : '#';} catch {return '#';} };
const external = u => `href="${esc(safeURL(u))}" target="_blank" rel="noopener noreferrer"`;
const today = () => new Intl.DateTimeFormat('en-CA', {timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
const dayOf = value => value ? new Intl.DateTimeFormat('en-CA', {timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(value)) : '';
const date = value => {if(!value || !Number.isFinite(Date.parse(value))) return 'Not supplied';return new Intl.DateTimeFormat('en-IN',{day:'numeric',month:'short',year:'numeric',timeZone:'Asia/Kolkata'}).format(new Date(value));};
const age = value => value ? (Date.now()-Date.parse(value))/86400000 : Infinity;
const recentPosting = j => Number.isFinite(Date.parse(j.posted_at)) && age(j.posted_at)>=0 && age(j.posted_at)<=7;
const fresh = j => recentPosting(j) && dayOf(j.posted_at) === today();
const foundToday = j => dayOf(j.first_seen) === today();
const stale = j => j.verification==='community snapshot' ? age(j.upstream_source?.observed_at)>3 : age(j.last_seen)>7;
const available = j => j.status === 'open' && !stale(j);
const validEmail = s => /^[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}$/i.test(s);
const emailLink = (email, title='') => validEmail(email) ? `mailto:${encodeURIComponent(email)}?subject=${encodeURIComponent(title ? title + ' — application' : 'Job application')}` : '#';
const colors = [['#eaf0fa','#56719d'],['#f2e9f8','#88609b'],['#fbefdf','#a37f4a'],['#e7f1e9','#578260'],['#f9e9e9','#ae6d6b']];
const initials = s => s.split(/\s+/).slice(0,2).map(x=>x[0]).join('').toUpperCase();
function toast(message){$('#toast').textContent=message;$('#toast').hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('#toast').hidden=true,4500);}
function readProgress(){try{const raw=JSON.parse(localStorage.getItem(KEY)||'{}');progress=validateProgress(raw);}catch{progress={};storageOK=false;}}
function validateProgress(raw){
  if(!raw || typeof raw!=='object' || Array.isArray(raw)) throw new Error('Invalid progress file');
  const clean={};
  for(const [id,p] of Object.entries(raw)){
    if(!/^[a-f0-9]{20}$/.test(id) || !p || typeof p!=='object') continue;
    clean[id]={saved:!!p.saved,applied:!!p.applied,appliedDate:/^\d{4}-\d{2}-\d{2}$/.test(p.appliedDate||'')?p.appliedDate:'',notes:String(p.notes||'').slice(0,10000),followedUp:!!p.followedUp,updatedAt:Number.isFinite(Date.parse(p.updatedAt))?p.updatedAt:new Date(0).toISOString()};
  }
  return clean;
}
function persist(){try{localStorage.setItem(KEY,JSON.stringify(progress));storageOK=true;}catch{storageOK=false;toast('Browser storage unavailable. Export a backup before leaving.');}}
function updateProgress(id, changes){progress[id]={...(progress[id]||{}),...changes,updatedAt:new Date().toISOString()};persist();render();}
function download(name, content, type){const url=URL.createObjectURL(new Blob([content],{type}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function backup(){download(`localjobs-progress-${today()}.json`,JSON.stringify({schema_version:1,exported_at:new Date().toISOString(),progress},null,2),'application/json');toast('Backup exported. Keep this file to restore your progress.');}
function contactRows(){return companies.filter(c=>!c.excluded).flatMap(c=>(c.emails||[]).map(e=>({...e,company:c.name,company_id:c.id,website:c.website})));}
function counts(){
  const newCount=jobs.filter(j=>fresh(j)&&available(j)).length;
  const appliedCount=Object.values(progress).filter(p=>p.applied).length;
  $('#stat-open').textContent=jobs.filter(j=>available(j)&&foundToday(j)).length;
  $('#stat-new').textContent=newCount;
  $('#stat-emails').textContent=new Set(contactRows().map(e=>e.address)).size;
  $('#stat-applied').textContent=appliedCount;
  $('#nav-all').textContent=jobs.length;
  $('#nav-new').textContent=newCount;
  $('#nav-found').textContent=jobs.filter(j=>available(j)&&foundToday(j)).length;
  $('#nav-saved').textContent=Object.values(progress).filter(p=>p.saved).length;
  $('#nav-applied').textContent=appliedCount;
  $('#nav-oss').textContent=new Set((oss.repositories||[]).map(r=>r.organization.toLowerCase())).size;
}
function filteredJobs(){
  const query=$('#search').value.toLowerCase().trim(), level=$('#level').value;
  return jobs.filter(j=>{
    const p=progress[j.id]||{};
    if(view==='new'&&!fresh(j))return false;
    if(view==='found'&&!foundToday(j))return false;
    if(view==='saved'&&!p.saved)return false;
    if(view==='applied'&&!p.applied)return false;
    if(filters.has('open')&&!filters.has('archive')&&!['applied','saved'].includes(view)&&!available(j))return false;
    if(filters.has('recent')&&!['applied','saved','found'].includes(view)&&!recentPosting(j))return false;
    if(filters.has('week')&&age(j.first_seen)>7)return false;
    if(filters.has('email')&&!(j.emails||[]).length)return false;
    if(filters.has('tech')&&!/engineer|developer|software|data|machine learning|ai\b|qa\b|design|product|security|devops|research/i.test(j.title))return false;
    if(level&&!j.level.includes(level))return false;
    if(query&&!`${j.title} ${j.company} ${j.excerpt} ${j.location}`.toLowerCase().includes(query))return false;
    return true;
  }).sort((a,b)=>$('#sort').value==='company'?a.company.localeCompare(b.company):$('#sort').value==='posted'?(Date.parse(b.posted_at)||0)-(Date.parse(a.posted_at)||0):Date.parse(b.first_seen)-Date.parse(a.first_seen));
}
function jobCard(j,index){
  const p=progress[j.id]||{}, palette=colors[j.company.charCodeAt(0)%colors.length];
  const tags=[`<span class="tag">${esc(j.level)}</span>`];
  if(j.upstream_source)tags.push(`<span class="tag review">${j.verification==='community snapshot'?'Community feed · check requirements':j.verification==='community board lead'?'Registry board · check employer':'Community discovery'}</span>`);
  if(!j.posted_at)tags.push('<span class="tag review">Posting date unknown</span>');
  else if(age(j.posted_at)>7)tags.push('<span class="tag">Posted over 7 days ago</span>');
  if(j.emails?.length) tags.push('<span class="tag email">＠ Hiring email</span>');
  if(j.review_required)tags.push('<span class="tag review">Confirm on career page</span>');
  if(j.status==='closed')tags.push(`<span class="tag closed">${j.exclusion_reason?'Source excluded':'Archived'}</span>`);
  else if(stale(j))tags.push('<span class="tag review">Not recently seen</span>');
  const due=p.applied&&p.appliedDate&&!p.followedUp&&age(p.appliedDate+'T00:00:00+05:30')>=7;
  if(due) tags.push('<span class="tag review">Follow-up due</span>');
  return `<article class="job"><div class="company-mark" style="background:${palette[0]};color:${palette[1]}">${esc(initials(j.company))}</div><div class="job-main"><h3 class="job-title"><button class="title-button" data-detail="${j.id}">${esc(j.title)}</button>${fresh(j)?'<span class="tag fresh">POSTED TODAY</span>':''}</h3><div class="job-meta"><span class="company-name">${esc(j.company)}</span><span class="separator">·</span><span>${esc(j.location.length>90?'Bengaluru · see details':j.location)}</span><span class="separator">·</span><span>${j.source==='website'?'Company careers':esc(j.source.split(':')[0])}</span></div><div class="tags">${tags.join('')}</div><div class="job-date">Found ${date(j.first_seen)}${j.posted_at?' · Posted '+date(j.posted_at):''}${j.verification==='community snapshot'?' · Source checked '+date(j.upstream_source?.observed_at):''} · Last seen ${date(j.last_seen)}</div></div><div class="job-actions"><button class="icon-button save ${p.saved?'is-saved':''}" data-save="${j.id}" aria-label="${p.saved?'Unsave':'Save'} ${esc(j.title)}" aria-pressed="${!!p.saved}">${p.saved?'◆':'◇'}</button><div><a class="button secondary" ${external(j.url)}>View role ↗</a><label class="applied-control"><input type="checkbox" data-applied="${j.id}" ${p.applied?'checked':''}>Applied</label></div></div></article>`;
}
const currentIssues = r => age(r.issues_checked_at)<=14 ? (r.issues||[]).filter(i=>age(i.updated_at)<=30) : [];
function ossRows(){
  const query=$('#search').value.toLowerCase().trim().split(/\s+/).filter(Boolean), language=$('#oss-language').value, kind=$('#oss-kind').value, location=$('#oss-location').value, project=$('#oss-project').value;
  const rows=(oss.repositories||[]).filter(r=>{
    if(age(r.checked_at)>30||age(r.last_push)>45)return false;
    if(project==='product'&&!r.startup_project)return false;
    if(project==='company'&&!r.company_linked&&!r.startup_project)return false;
    if(language&&r.language!==language)return false;
    if(location==='india'&&!r.india_verified)return false;
    if(location==='bengaluru'&&!r.bengaluru)return false;
    const issues=currentIssues(r);
    if(kind==='beginner'&&!issues.some(i=>i.beginner))return false;
    if(kind==='issues'&&!issues.length)return false;
    return query.every(w=>[r.full_name,r.org_name,r.location,r.language,r.description,...issues.flatMap(i=>[i.title,...(i.labels||[])])].join(' ').toLowerCase().includes(w));
  });
  return rows.sort((a,b)=>{
    const count=r=>currentIssues(r).filter(i=>i.beginner).length;
    return count(b)-count(a)||Number(age(b.last_merged_pr_at)<=30)-Number(age(a.last_merged_pr_at)<=30)||Number(!!b.bengaluru)-Number(!!a.bengaluru)||Date.parse(b.last_push)-Date.parse(a.last_push);
  });
}
function ossCard(r){
  const issues=currentIssues(r);
  const visible=$('#oss-kind').value==='beginner'?issues.filter(i=>i.beginner):issues;
  const location=r.location||'Location not published';
  return '<article class="contact"><div class="oss-content"><h3><a '+external(r.repo_url)+'>'+esc(r.full_name)+'</a></h3><p>'+esc(r.company_name||r.org_name)+' · '+esc(location)+' · '+esc(r.language||'Language not listed')+'</p><div class="tags"><span class="tag">'+esc(r.license)+'</span><span class="tag">'+(Number(r.stars)||0).toLocaleString()+' stars</span><span class="tag">'+esc(r.source)+'</span>'+(r.bengaluru?'<span class="tag fresh">Bengaluru</span>':r.india_verified?'<span class="tag">India</span>':'<span class="tag review">India link unverified</span>')+'</div><p>'+esc(r.description)+'</p><p>Last pushed '+date(r.last_push)+' · Issue snapshot '+date(r.issues_checked_at)+'</p>'+(r.startup_project?'<p><span class="tag fresh">Startup / product project</span> '+esc(r.product_category||'')+'</p>':'')+(age(r.activity_checked_at)<=14&&age(r.last_merged_pr_at)<=30?'<p>Recent review activity: a merged PR observed within 30 days.</p>':'')+'<h4>Contribution leads</h4>'+(visible.length?visible.slice(0,5).map(i=>'<p><a '+external(i.url)+'>&#35;'+Number(i.number)+' '+esc(i.title)+'</a> '+(i.beginner?'<span class="tag fresh">Beginner label</span>':'')+'<small> · Unassigned at last check · '+date(i.updated_at)+'</small></p>').join(''):'<p>No recent unassigned issues verified. Browse the repository directly.</p>')+'<div class="contact-actions"><a class="button primary" '+external(r.contributing_url||r.repo_url+'/contribute')+'>Start contributing ↗</a><a class="button secondary" '+external(r.company_url||r.org_url)+'>Company / organization ↗</a><a class="button secondary" '+external(r.repo_url+'/issues')+'>All issues ↗</a><a class="button secondary" '+external(r.repo_url+'/pulls')+'>Pull requests ↗</a></div></div></article>';
}
function renderOSS(){
  const rows=ossRows();
  $('#result-count').textContent=rows.length+' repositories · '+new Set(rows.map(r=>r.organization.toLowerCase())).size+' organizations';
  $('#list').innerHTML='<div class="health-summary">Product-company projects with recognized open-source licenses and commits within 45 days. Current funding stage is not verified. Issues were active within 30 days when checked. Unassigned issues are leads, not permission to claim them; read contribution guidelines and check for existing PRs. Organization location is self-reported; curated projects without verified geography are labeled. <br>Last OSS refresh: '+date(oss.generated_at)+(oss.errors?.length?' · '+oss.errors.length+' source errors':'')+'</div>'+(rows.length?rows.slice(0,limit).map(ossCard).join(''):'<div class="empty"><strong>No matching repositories yet.</strong>Try fewer filters, or check after the next OSS discovery run.</div>');
  filtered=rows;$('#load-more').hidden=rows.length<=limit;
}

function render(){
  counts();
  const titles={found:['First discovered today','New to this tracker today. Employer posting dates may be earlier or unknown; check each date label.'],all:['Find your next opportunity','Defaults to employer-posted in the last 7 days. Turn off that filter to browse older or undated roles.'],new:['Posted by employers today','Employer posting date is today in India time. Discovery date is shown separately.'],saved:['Worth a closer look','Your shortlist, ready when you are.'],applied:['Every application is a step forward','Your application history, including archived opportunities.'],contacts:['A more direct connection','Company-published hiring contacts. Check evidence and follow the employer’s instructions.'],oss:['Build in the open','Discover active engineering organizations, licensed repositories and unassigned contribution leads.'],sources:['Know where it comes from','Discovery coverage, successful checks, and sources that need attention.']};
  $('#view-title').textContent=titles[view][0];$('#view-subtitle').textContent=titles[view][1];$('#breadcrumb-view').textContent=view==='all'?'Opportunities':view[0].toUpperCase()+view.slice(1);
  $$('.nav-item').forEach(b=>{b.classList.toggle('active',b.dataset.view===view);b.setAttribute('aria-current',b.dataset.view===view?'page':'false');});
  $$('.chip').forEach(b=>{b.classList.toggle('active',filters.has(b.dataset.filter));b.setAttribute('aria-pressed',filters.has(b.dataset.filter));});
  $('#level').hidden=['contacts','sources','oss'].includes(view);$('#sort').hidden=['contacts','sources','oss'].includes(view);$('.filter-chips').hidden=['contacts','sources','oss'].includes(view);for(const id of ['#oss-language','#oss-kind','#oss-location','#oss-project'])$(id).hidden=view!=='oss';$('#search').placeholder=view==='oss'?'Search repositories, languages, issues…':'Search roles, companies, skills…';
  $('#load-more').hidden=true;
  const query=$('#search').value.toLowerCase().trim();
  if(view==='oss'){renderOSS();}
  else if(view==='contacts'){
    const contacts=contactRows().filter(c=>`${c.company} ${c.address}`.toLowerCase().includes(query));
    $('#result-count').textContent=`${contacts.length} published contacts`;
    $('#list').innerHTML=contacts.length?contacts.map(c=>`<article class="contact"><div><h3>${esc(c.company)} ${age(c.last_verified)>30?'<span class="tag review">Recheck source</span>':''}</h3><a href="${esc(emailLink(c.address))}">${esc(c.address)}</a><p>Last verified ${date(c.last_verified)} · Hiring status depends on the role</p></div><div class="contact-actions"><button class="button secondary" data-copy="${esc(c.address)}">Copy email</button><a class="button secondary" ${external(c.source_url)}>Source evidence ↗</a></div></article>`).join(''):'<div class="empty"><strong>No matching published contacts.</strong>Company emails appear only after a source confirms them.</div>';
    filtered=contacts;
  }else if(view==='sources'){
    const rows=companies.filter(c=>`${c.name} ${c.website} ${c.crawl_status}`.toLowerCase().includes(query)).sort((a,b)=>a.name.localeCompare(b.name));
    $('#result-count').textContent=`${rows.length} companies in discovery`;
    $('#list').innerHTML=`<div class="health-summary"><strong>Scheduled for 8:17 AM, 2:17 PM and 8:17 PM IST.</strong> GitHub may delay a scheduled run.<br>Latest attempt: ${date(health.generated_at)} · ${health.companies_reached||0}/${health.companies_attempted||0} companies reached · ${health.new_jobs||0} newly discovered roles.<br>Discovery: curated company sites + YC community directory${health.discovery?.peakxv?' + Peak XV portfolio':''}${health.discovery?.brave?' + Brave search':''}. <a href="https://github.com/San245o/localjobs/actions" target="_blank" rel="noopener noreferrer">View Actions runs ↗</a>${(health.errors||[]).map(e=>`<p>${esc(e.source)}: ${esc(e.error)}</p>`).join('')}</div>`+rows.map(c=>`<div class="health-row"><div><strong><a ${external(c.website)}>${esc(c.name)}</a></strong><small>${esc(c.discovery_source)} · Last success ${date(c.last_success)}</small></div><span class="health-status ${esc(c.crawl_status||'failed')}">${esc(c.crawl_status||'queued')}</span><div class="health-errors">${c.pages_checked||0} pages · ${(c.boards||[]).length} supported boards · ${(c.emails||[]).length} contacts${(c.errors||[]).slice(0,2).map(e=>`<div>${esc(e.error)}</div>`).join('')}</div></div>`).join('');
    if(health.shared_sources){
      const shared=health.shared_sources;
      const watch=shared.sources?.find(s=>s.name==='Live Bengaluru hiring-board watch');
      if(watch)$('#list').insertAdjacentHTML('afterbegin',`<div class="health-summary"><strong>Hiring boards: every 3 hours.</strong> GitHub may delay runs.<br>Last board refresh: ${date(shared.checked_at)} · ${Number(watch.boards_reached)||0}/${Number(watch.boards_checked)||0} boards reached · ${Number(watch.targets)||0} targets watched.<br>Found in this sweep: ${Number(shared.new_jobs)||0} previously unseen roles. Publication dates are shown separately.${(watch.failures||[]).length?'<br>'+Number(watch.failures.length)+' boards failed; their prior listings were retained.':''}</div>`);
      $('#list').insertAdjacentHTML('afterbegin','<div class="health-summary"><strong>Shared open-data sources</strong><br>'+(shared.sources||[]).map(s=>'<a '+external(s.url)+'>'+esc(s.name)+'</a> · '+esc(s.license)+' · '+esc(s.status)+(s.snapshot_at?' · Snapshot '+date(s.snapshot_at):'')+(s.accepted!==undefined?' · '+Number(s.accepted)+' matching roles':'')+(s.new_board_leads!==undefined?' · '+Number(s.new_board_leads)+' new board leads':'')+(s.note?'<br>'+esc(s.note):'')).join('<br>')+'</div>');
    }
    filtered=rows;
  }else{
    filtered=filteredJobs();$('#result-count').textContent=`${filtered.length} opportunities`;
    $('#list').innerHTML=filtered.length?filtered.slice(0,limit).map(jobCard).join(''):`<div class="empty"><strong>${view==='new'?'No employer-dated openings posted today yet.':view==='applied'?'Your first step starts here.':'No matches just yet.'}</strong>${view==='applied'?'Tick “Applied” on a role to track it here.':'No roles match these filters. Older and undated roles may still be available.'}<p><button class="button secondary" id="show-open">Show all open roles</button></p></div>`;
    $('#load-more').hidden=filtered.length<=limit;
  }
}
function detail(id){
  const j=jobs.find(j=>j.id===id);if(!j)return;
  const p=progress[id]||{};
  $('#detail-body').innerHTML=`<div class="dialog-content"><div class="eyebrow">${esc(j.company)} · ${esc(j.level)}</div><h2>${esc(j.title)}</h2><p>${esc(j.location)}<br>Discovered ${date(j.first_seen)} · Employer posted ${date(j.posted_at)}</p>${j.review_required?'<div class="notice">Matched on a company career page. Confirm the requirements and availability before applying.</div>':''}<div class="excerpt">${esc(j.excerpt||'Read the full role on the company’s hiring page.')}</div><div class="detail-actions"><a class="button primary" ${external(j.url)}>Open application page ↗</a><button class="button secondary" data-save="${id}">${p.saved?'Unsave role':'Save role'}</button></div>${j.upstream_source?`<div class="evidence"><strong>Discovered through ${esc(j.upstream_source.name)}</strong><p>${j.verification==='community snapshot'?'Community snapshot; requirements and current availability need employer confirmation. Source observation: '+date(j.upstream_source.observed_at):esc(j.upstream_source.note||'Original discovery attribution retained; see current source label.')}</p><a ${external(j.upstream_source.url)}>Dataset source and attribution ↗</a> · ${esc(j.upstream_source.license)}</div>`:''}<h3>Company-published contacts</h3>${j.emails?.length?j.emails.map(e=>`<div class="evidence"><strong>${esc(e.address)}</strong><p>${esc(e.evidence)}</p><a ${external(e.source_url)}>Source evidence ↗</a> · <a href="${esc(emailLink(e.address,j.title))}">Draft an email</a><p>Last verified ${date(e.last_verified)}. This may be a company-wide contact; follow the role’s instructions.</p></div>`).join(''):'<p>No application email verified. Use the official application page.</p>'}<h3>Your application</h3><label class="applied-control" style="justify-content:flex-start"><input id="detail-applied" type="checkbox" ${p.applied?'checked':''}> I’ve applied for this role</label><label class="field">Application date<input id="application-date" type="date" value="${esc(p.appliedDate||'')}" max="${today()}"></label><label class="field">Private notes<textarea id="notes" placeholder="Resume version, who you spoke to, next steps…">${esc(p.notes||'')}</textarea></label><label class="applied-control" style="justify-content:flex-start"><input id="followed-up" type="checkbox" ${p.followedUp?'checked':''}> I’ve sent my one follow-up</label><p class="followup">If appropriate, follow up once after a week. Your notes and application status stay in this browser.</p><button id="save-progress" class="button primary">Save progress</button></div>`;
  $('#save-progress').onclick=()=>{const applied=$('#detail-applied').checked;updateProgress(id,{applied,appliedDate:applied?($('#application-date').value||today()):'',notes:$('#notes').value,followedUp:$('#followed-up').checked});$('#detail').close();toast('Your progress is saved.');};
  $('#detail').showModal();
}
function exportList(){
  const columns=view==='oss'?['organization','org_name','full_name','location','license','language','stars','repo_url','org_url','last_push','issues_checked_at']:view==='contacts'?['company','address','source_url','last_verified']:view==='sources'?['name','website','discovery_source','crawl_status','last_success']:['company','title','location','level','url','first_seen','posted_at','last_seen','status','emails','applied','notes'];
  const csv=[columns,...filtered.map(row=>columns.map(k=>k==='emails'?(row.emails||[]).map(e=>e.address).join('; '):k==='applied'?!!progress[row.id]?.applied:k==='notes'?progress[row.id]?.notes||'':row[k]??''))].map(row=>row.map(v=>{let s=String(v);if(/^[=+@\-\t\r]/.test(s))s="'"+s;return '"'+s.replace(/"/g,'""')+'"';}).join(',')).join('\r\n');
  download(`localjobs-${view}-${today()}.csv`,'\ufeff'+csv,'text/csv;charset=utf-8');
}
document.addEventListener('click',async e=>{
  const nav=e.target.closest('[data-view]');if(nav){view=nav.dataset.view;limit=30;window.history?.replaceState(null,'','#'+view);render();}
  if(e.target.closest('#reset-filters')||e.target.closest('#show-open')){if(e.target.closest('#show-open')){view='all';window.history?.replaceState(null,'','#all');}filters=new Set(['open']);$('#search').value='';$('#level').value='';if(view==='oss')for(const id of ['#oss-project','#oss-location','#oss-language','#oss-kind'])$(id).value='';limit=30;render();}
  const filter=e.target.closest('[data-filter]');if(filter){const f=filter.dataset.filter;if(filters.has(f))filters.delete(f);else filters.add(f);if(f==='archive'&&filters.has(f))filters.delete('open');if(f==='open'&&filters.has(f))filters.delete('archive');limit=30;render();}
  const save=e.target.closest('[data-save]');if(save){const id=save.dataset.save;updateProgress(id,{saved:!progress[id]?.saved});if($('#detail').open){$('#detail').close();detail(id);}toast(progress[id].saved?'Added to your shortlist.':'Removed from saved roles.');}
  const role=e.target.closest('[data-detail]');if(role)detail(role.dataset.detail);
  const copy=e.target.closest('[data-copy]');if(copy){try{await navigator.clipboard.writeText(copy.dataset.copy);toast('Email copied.');}catch{toast('Copy unavailable. Select and copy the address instead.');}}
  if(e.target.closest('.dialog-close'))e.target.closest('dialog').close();
});
document.addEventListener('change',e=>{if(e.target.matches('[data-applied]')){const id=e.target.dataset.applied;updateProgress(id,{applied:e.target.checked,appliedDate:e.target.checked?(progress[id]?.appliedDate||today()):''});toast(e.target.checked?'Application recorded. You’ve taken a step.':'Application tick removed.');}});
$('#search').addEventListener('input',()=>{limit=30;render();});
$('#level').addEventListener('change',render);$('#sort').addEventListener('change',render);for(const id of ['#oss-language','#oss-kind','#oss-location','#oss-project'])$(id).addEventListener('change',()=>{limit=30;render();});
$('#load-more').onclick=()=>{limit+=30;render();};
$('#backup').onclick=backup;$('#footer-backup').onclick=backup;$('#export-list').onclick=exportList;
$('#restore').onclick=()=>$('#import-file').click();
$('#import-file').onchange=async e=>{try{const f=e.target.files[0];if(!f)return;if(f.size>5_000_000)throw new Error('File too large');const data=JSON.parse(await f.text());if(data.schema_version!==1||!data.progress)throw new Error('Choose a localjobs progress backup');const incoming=validateProgress(data.progress);for(const [id,p]of Object.entries(incoming)){if(!progress[id]||Date.parse(p.updatedAt)>Date.parse(progress[id].updatedAt||0))progress[id]=p;}persist();render();toast('Backup merged. The most recent changes were kept.');}catch(err){toast('Could not import: '+err.message);}finally{e.target.value='';}};
$('#about-button').onclick=()=>$('#about').showModal();
window.addEventListener('storage',e=>{if(e.key===KEY){readProgress();render();}});
async function init(){
  readProgress();
  const requested=window.location?.hash?.slice(1);if(['all','found','new','saved','applied','contacts','oss','sources'].includes(requested))view=requested;
  try{
    const paths=['jobs','companies','health'];const responses=await Promise.all(paths.map(async p=>{const r=await fetch(`data/${p}.json`,{cache:'no-cache'});if(!r.ok)throw new Error(p+' data unavailable');return r.json();}));
    jobs=responses[0].jobs||[];companies=responses[1].companies||[];health=responses[2];
    try{const r=await fetch('data/oss.json',{cache:'no-cache'});if(r.ok)oss=await r.json();}catch{}
    $('#oss-language').innerHTML='<option value="">All languages</option>'+[...new Set((oss.repositories||[]).map(r=>r.language).filter(Boolean))].sort().map(s=>'<option value="'+esc(s)+'">'+esc(s)+'</option>').join('');
    $('#updated').textContent='Last refresh '+date(responses[0].generated_at);
    $('#stale-warning').hidden=true;
    if(age(responses[0].generated_at)>2){$('#stale-warning').hidden=false;$('#stale-warning').textContent='The job data is more than two days old. Check Sources & health or the GitHub Actions run.';}
    if(!storageOK){$('#stale-warning').hidden=false;$('#stale-warning').textContent='Browser storage is unavailable or your saved data could not be read. Export progress before leaving.';}
    render();
  }catch(err){$('#list').innerHTML='<div class="empty"><strong>Couldn’t load the radar.</strong>Refresh the page. If this is a local copy, serve the docs folder with an HTTP server.</div>';$('#updated').textContent='Data unavailable';$('#result-count').textContent='';console.error(err);}
}
if(typeof window.setInterval==='function')window.setInterval(init,15*60*1000);
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible')init();});
init();
