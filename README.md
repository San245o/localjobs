# localjobs

## Direct hiring-board watch and discovery counters

The independent **Watch Bengaluru hiring boards** workflow runs every three
hours (`17 */3 * * *` UTC, subject to GitHub scheduling delays). It reads the
licensed ConorsCode registry to identify companies with Bengaluru roles at any
seniority, then reads their complete supported public ATS boards for internships
and entry-level openings. It also monitors boards already known to localjobs.
This operates independently of the slower company-homepage discovery schedule.
At most 100 boards are checked per run, with four workers and rotation through
older unchecked targets. Known targets survive upstream feed outages. Failed
boards do not count as complete snapshots and never close prior listings.

Run `python -m collector.fast_watch` for this focused refresh. The full collector
also performs this watch. Results join `jobs.json` through the existing stable-ID
merge; applied history is retained. `board_watch.json` records target state and
`fast_watch_health.json` reports reachability, role observations and newly found
counts. A successful request does not guarantee a new matching role.

**Found today** means first discovered by localjobs today, in India time.
**Posted today** means the employer's supplied publication date is today.
They are separate counters and views. Found today can include older or undated
postings, which are explicitly labelled. The default jobs view still requires
an employer date within seven days. Clear filters or Show all open roles exposes
older/undated listings without presenting them as recently posted. Sidebar views
can be bookmarked with hashes, for example `#found`, `#new`, or `#oss`.
An open dashboard reloads its data every 15 minutes and when the tab becomes
visible, retaining its current view and saved application progress.

## Startup contribution radar

Open Source defaults to the **Startup / product projects** filter. The curated
list in `config/oss_projects.json` currently contains 21 product-company
projects, including Composio, Plane, Unstract, Appwrite, Firecrawl, Trigger.dev,
Kestra, Mem0, Unsloth, Zep, Onlook, ToolJet, Appsmith and Hoppscotch. This
describes the project's product/company association, not a verified funding
stage or hiring claim. Geography comes separately from the organization's
self-reported GitHub location; the list includes global projects.

The collector requires recognized open-source licenses, a repository push
within 45 days, and unassigned issues updated within 30 days. Click **Start
contributing** for the actual guide reported by GitHub, or GitHub's contribution
page if no guide is reported. A recent-merged-PR signal samples the ten most
recently updated closed PRs; it is evidence of some review activity, not a
maintainer response-time or hiring guarantee. Read the guide, inspect existing
PRs and discuss a useful change before investing substantial effort.

Company crawls also retain GitHub organization links published in navigation,
footer/social links, or matching the company's website brand. These candidates
feed the OSS organization queue after each job crawl. They are labelled as
company-linked discovery, not proof that every linked repository is a product.
API work is bounded at 220 requests per scheduled run, up to 30 curated seeds,
six organizations and 24 issue snapshots. Mixed or unrecognized license metadata
is excluded from automatic listing rather than presumed permissive.

## Freshness and community source integrations

The dashboard now defaults to **employer-posted within the last seven days**.
"Posted today" uses the employer's posting date in Asia/Kolkata. A role first
discovered today can still be old, so `first_seen` never qualifies it for these
views. Undated and older roles remain in the cumulative list: turn off the
"Posted last 7 days" filter to browse them. Applied and Saved history ignores
that freshness filter.

Two licensed sources supplement direct collection on every scheduled run:

- **[ConorsCode/open-jobs-data](https://github.com/ConorsCode/open-jobs-data)**:
  consume the maintained CSV snapshot across nine ATS providers, keeping only
  Bengaluru early-career title matches. Both the global snapshot and each row's
  observation must be at most 72 hours old. The feed omits full descriptions,
  so imported roles require checking the employer's eligibility requirements.
  Preserve the employer posting date separately from source observation and
  our first discovery. Fetch failures retain prior history without resetting
  its freshness. Empty or changed schemas are treated as failures.
- **[elliottdehn/open-jobs](https://github.com/elliottdehn/open-jobs)**:
  the project stopped collecting jobs in October 2026. Use its CC0 board
  identifier registry only as leads for existing employers, with exact name
  and website-brand agreement. Candidate boards are checked live using our ATS
  adapters. Their employer association stays labelled for review until an
  official company link confirms it. No frozen job snapshot is imported.

Shared-feed records are deduplicated against direct records using posting
identities, keeping the existing tracker ID and first discovery date. Direct
records win when both sources return the same posting. Each role retains
upstream attribution. `docs/data/shared_sources.json` reports source freshness,
accepted rows, new board leads and failures. New feed-only employers without
an independently resolved company website are not crawled for email addresses.
Company-stage verification is unavailable: these feeds include established
employers as well as startups.

Source reuse notices are published at [THIRD_PARTY_NOTICES.txt](docs/THIRD_PARTY_NOTICES.txt).
Smeerdev/Job-finder-agent and FresherFlow/India-Jobs-Internships were reviewed
as references but not bulk imported because no explicit repository license was
found. trylynceus/jobs has CC-BY-4.0 compilation terms, but its checked snapshot
was from October and is not included as a live feed.

The hosted collector uses the runner's installed **Google Chrome** (`browser_channel: chrome`) with Chromium sandboxing enabled. Both PR validation and publishing run `python -m collector.browser_smoke`, which launches the real browser and extracts a JavaScript-rendered test job. A failed browser check publishes static results when possible and marks the workflow failed. This catches browser startup failures that mocked parser tests cannot detect. Local browser mode requires Chrome installed, or remove `browser_channel` to use a locally installed Playwright Chromium.

HTML job matching rejects advice questions, generic internship/job lists, course signup destinations and recruitment-agency marketing pages. Previously collected matches rejected by these rules are archived with their stable IDs and history retained. This reduces known false positives; HTML matches still require checking the employer's page.

A daily Bengaluru startup job radar, with company-published hiring emails and a private, browser-local application tracker.

**[Open the dashboard](https://san245o.github.io/localjobs/)** · **[Workflow runs](https://github.com/San245o/localjobs/actions/workflows/update.yml)**

## What runs automatically

GitHub Actions runs `python -m collector.run` three times daily at **08:17, 14:17 and 20:17 IST** (`47 2,8,14 * * *` UTC), commits the updated public dataset, and deploys `docs/` to GitHub Pages in the same workflow. You can also use **Actions → Discover jobs and publish → Run workflow**. GitHub schedules are best effort, not an exact-time guarantee.

The pipeline:

1. Load curated Indian startup sites and refresh the **YC community directory**, keeping active companies with a Bengaluru/Bangalore location. Also scan **Peak XV's official portfolio**, following published company website links for entries explicitly labelled India. The directories are lead sources, not evidence of an open role or verified email. Portfolio candidates can be elsewhere in India; only explicitly Bengaluru job locations enter the job list.
2. Visit company homepages, career pages, and linked career/detail pages, observing robots.txt and crawl delays. Discover ATS board identifiers from links the company actually publishes. Never guess email addresses or ATS slugs.
3. Read public **Greenhouse, Lever, Ashby, Workable, Recruitee, SmartRecruiters, and Pinpoint** board endpoints. Read `JobPosting` JSON-LD on custom sites. For simpler HTML pages, extract bounded role blocks with role, location and application cues; these are marked “Confirm on career page.” Individual providers may block access or change their public interfaces.
4. Keep roles whose job location explicitly mentions Bengaluru/Bangalore. Internships, explicit minimum experience of 0–1 year, and junior/trainee/new-grad titles are included. Senior titles and descriptions requiring more than one year are excluded. Roles with an unclear experience requirement are labelled for review. This is a conservative heuristic, not an eligibility guarantee. A “1–3 years” role is eligible at its stated minimum and still needs your review.
5. Extract only company-domain email addresses from visible hiring text or mailto links, with source URL, context, and last verification time. Exclude obvious sales, support, accommodation, fraud-reporting, partnership and referral contexts. Email availability does not imply that a matching role is currently open, and delivery is not tested.
6. Deduplicate by company + board + requisition identifier. Keep cumulative history. `first_seen` never resets on an ordinary refresh. **New today means discovered today in Asia/Kolkata, not posted today.** Employer posting dates are independent and may be unavailable. Reopened roles preserve their original discovery date.
7. After two complete successful ATS snapshots omit a role, archive it. Failed requests never close jobs. HTML sources do not provide complete snapshots, so their absence does not automatically close a role. Anything not observed for seven days is marked stale and hidden by the default Open filter.

There is no promise of new jobs every day. Some days should have zero new results. Source health makes gaps and blocked sources visible.

## Track your applications

- Save a role, tick **Applied**, and click its title to add a date, private notes, or a follow-up tick.
- **Applied** preserves roles even after they are archived. Follow-up reminders appear after seven days unless you mark your one follow-up done.
- Application progress is saved in `localStorage` on this browser and origin. It is **not synced across devices** or committed to GitHub. Clearing browser data removes it.
- Use **Back up progress** and the adjacent restore button to move between devices. Restore merges records by last-edit timestamp. Backups contain your notes; keep them private.
- **Export list** exports the current filtered view as CSV. CSV application exports include private notes; share deliberately.
- Email links only open your own email application. The collector never sends email or submits applications.

## Increase coverage

### Add companies without any API key

Edit `config/companies.json`:

```json
{"name":"A startup","website":"https://company.example","careers_url":"https://company.example/careers"}
```

The careers URL can be on a company subdomain. Linked supported ATS boards are detected automatically. YC companies are refreshed every run; the registry is cumulative. If it grows beyond the per-run budget, least-recently-attempted companies are processed first, so all candidates rotate through.

**Automatic expansion without keys:** each daily run refreshes YC and visits up to three Peak XV directory pages plus 40 portfolio profiles. A persisted cursor and profile history rotate through the portfolio rather than starting with the same companies every day. Unseen profiles go first; successfully read profiles are rechecked monthly. Failed profiles become retry-eligible after a day. Published company website links become candidates, and the ordinary collector checks their careers pages. This grows the registry beyond the original seed list.

Other useful lead sources include accelerator cohorts, incubator demo days and additional investor directories. Add the **official company site** after checking the lead. Third-party email lists and social posts are not sufficient email evidence. The project does not contain dedicated crawlers for every investor directory or JavaScript-heavy ATS. Blume was investigated but returned HTTP 403 and is not crawled.

### Optional wider web discovery

Add a repository Actions secret called `BRAVE_SEARCH_API_KEY` to enable the search queries in `config/settings.json`. The core daily workflow works without it. Search results only contribute candidate company career URLs; actual role/contact evidence must still come from the company site. The Sources tab identifies these unreviewed search candidates. Search API usage may incur charges from your provider; it is disabled without a key.

Tune company/page budgets, worker count, timeouts and delays in `config/settings.json`. Defaults are 220 companies per run, eleven company pages each and eight workers. Active YC companies elsewhere in India are also discovery candidates; role location still must explicitly match Bengaluru. When published links are insufficient, the collector checks up to three same-domain sitemap documents and conventional career paths. Contact links are followed with the same evidence rules; no email addresses are generated. Pinpoint public postings are supported. Optional Brave discovery now uses nine targeted queries; check your quota before enabling. Avoid turning limits up blindly: inspect source health and respect site policies.

`excluded_domains` prevents known hiring aggregators from being treated as the employer. Existing records are retained as excluded archives, preserving application history. Weekday's client job listings are excluded for this reason.

### Optional Chromium fallback

GitHub Actions installs Playwright and verifies the runner's installed Chrome before enabling browser mode. The static collector still runs if this check fails, and the workflow reports the browser failure. Locally, install Chrome and the optional dependencies, then run:

```sh
pip install -r requirements-browser.txt
python -m collector.browser_smoke
python -m collector.run --browser
```

One sandboxed Chromium instance serves up to three isolated contexts concurrently. Only successfully reachable public pages are considered; JavaScript-heavy career pages without jobs or contacts get priority. A shared budget permits 50 render attempts per run, 20 seconds per page, and 80 network requests per page. Image/media/font requests, non-GET requests, unknown cross-site endpoints, redirects, service workers, and WebSockets are blocked; a small script/style CDN allowlist is permitted. Robots rules and public-address checks remain in force. These restrictions can break some dynamic pages; those sites are not bypassed. One explicitly labeled load-more jobs/companies button may be clicked.

Known public ATS endpoints observed during rendering are translated to supported board identifiers and reused by the existing collector. Arbitrary JSON APIs are not replayed. Newly discovered career URLs are saved for the next static run. Peak XV directory rendering is attempted if its ordinary HTML has no profile links. Other portfolio sources still need their own adapters.

The Actions summary and health JSON record browser availability, attempts, successful renders, failures and incremental parser gains (not necessarily net-new jobs after global deduplication). Unproductive employer pages are retried after three days. Browser launch requires a working Chromium sandbox; if unavailable, the run stays static and records the reason.

### Bulk startup discovery

The collector queries the public [Startup India 2026 community dataset](https://huggingface.co/datasets/YashJO/startup-india-2026) using Hugging Face's documented filter endpoint, with an offset persisted in docs/data/bulk_discovery.json. The dataset card declares Apache-2.0; upstream third-party data rights remain applicable. Only the startup name, published website and city/state are imported. Karnataka rows are filtered to Bengaluru or technology-related sectors; missing/invalid URLs, social networks, ATS hosts and aggregators are rejected. At most five pages (500 source rows, not 500 usable companies) per run are inspected. After exhaustion the feed is rechecked monthly. No token is required if the public endpoint is available; failures are visible in health.

Additional discovery adapters check Kalaari, Elevation, Together Fund and NSRCEL directories; only explicit website links are accepted, with profile rotation and optional Playwright when static parsing yields no links. Source formats or robots restrictions may limit coverage. Operators can also add config/startup_seeds.csv with columns name,website,location after reviewing company websites.

The registry deduplicates by normalized hostname (www prefix ignored). Existing company records are retained. At least half of available capacity is reserved for unseen companies when enough exist; remaining capacity refreshes overdue existing employers, with unused refresh slots going to unseen companies. Open-role companies are due daily, known contact companies every three days, other companies weekly, and failed companies after fourteen days. Actual refresh intervals depend on queue capacity. Job eligibility and explicit Bengaluru role location remain unchanged. The Actions summary records source-level candidate counts, attempted companies and companies with contacts. No company list is proof that a role is open or that an address is an application contact.

### Open-source contribution radar

The Open source sidebar is a separate discovery feed. Every scheduled workflow runs the read-only GitHub collector before the ordinary company crawl. It searches public organizations whose profiles explicitly mention Bengaluru, Bangalore or India and rotates a curated project list in config/oss_seeds.json. Curated projects with no India location evidence remain labeled as geography unverified. It retains non-fork, unarchived repositories with a recognized open-source SPDX license and a push within 120 days. Public code with unknown/custom licenses is not automatically treated as open source.

The collector checks recent open issues and good-first-issue labels, excludes pull requests, locked/assigned issues and obvious duplicate/invalid/in-progress labels, then displays up to 15 recent leads per repository. It refreshes repositories in rotation; issue snapshots older than 14 days are hidden, and repository snapshots older than 30 days are hidden. This is a bounded sample, not a complete list of all open issues. An unassigned issue is not necessarily available: read the contribution guide and check existing PRs before volunteering. The collector never claims issues, opens PRs or contacts maintainers.

It uses GitHub's workflow token only in the dedicated OSS step (no additional secret necessary) and a bounded API request budget. It preserves prior successful issue snapshots when requests fail. Run locally with the existing Python dependencies:

```sh
python -m collector.oss
```

Filter by language, geography and beginner-labeled or recent unassigned issues in the dashboard. Repository/organization discovery does not establish internship or hiring status.

## Run locally

Python 3.12+ and a modern browser are sufficient. No frontend build step.

```sh
python -m venv .venv
# Activate .venv for your operating system, then:
pip install -r requirements.txt
python -m unittest discover -s tests -v
node --test tests/frontend.test.cjs # optional local frontend contract checks (Node 22+)
python -m collector.run
python -m http.server 8765 --directory docs
```

Open http://localhost:8765. For a smaller check use `python -m collector.run --limit 10 --no-discovery`. Do not open `index.html` as a file URL: browsers restrict loading its JSON files.

## GitHub deployment

This repository uses Actions-based Pages deployment. **Settings → Pages → Build and deployment → Source: GitHub Actions** must be enabled. The workflow requires `contents: write`, `pages: write`, `id-token: write` and the `github-pages` environment. Branch rules that prevent the bot committing will need an appropriate repository-specific adjustment. The scheduled workflow must be on the default branch.

The collector job tests the parser, refreshes data and commits changes. The deployment job publishes the artifact. It does not depend on bot commits triggering a separate workflow (GitHub normally suppresses that). On a total crawl failure, the last good jobs snapshot is retained, failure health is published when possible, and the workflow ends failed so the problem is visible.

Public repositories with no activity for a long period may have scheduled workflows disabled by GitHub. Check Actions periodically and enable the workflow if GitHub disables it. A daily data commit normally keeps repository activity current.

## Data and limitations

| File | Purpose |
| --- | --- |
| `docs/data/jobs.json` | Cumulative job history, source, dates, evidence and availability |
| `docs/data/companies.json` | Cumulative company registry, discovered boards, hiring contacts and crawl results |
| `docs/data/health.json` | Latest run summary and discovery failures |
| `docs/data/history.json` | Last 365 run summaries |
| `docs/data/discovery.json` | Portfolio pagination cursor and profile discovery history |
| `config/companies.json` | Curated discovery seeds, not assertions that all are hiring |

Sites can require JavaScript, deny crawling, hide locations, or use unsupported providers such as some Workday/Darwinbox/Zoho configurations. Reaching a homepage does not mean the full job board was parsed. Check supported-board and page counts in Sources. The collector does not bypass CAPTCHAs or authentication. It validates public URLs, bounds downloads and timeouts, and does not access private networks.

Company headquarters are never used as a substitute for the role's actual location. General “remote India” roles are excluded unless Bengaluru is explicitly listed. Curated seeds include established startup-origin companies; this is not a funding-stage verification service. No emails from the supplied social-media reference were imported without checking a source.

## Research and references

Built independently; no implementation copied from these repositories:

- [ggambhirdev/shelf](https://github.com/ggambhirdev/shelf): layered ATS and portfolio discovery, plus incremental results.
- [husseinmohab/internship-tracker](https://github.com/husseinmohab/internship-tracker): scheduled collection and a static GitHub Pages dashboard.
- [hiratinspace/interninbox](https://github.com/hiratinspace/interninbox): public board adapters and JobPosting structured data.
- [yc-oss/api](https://github.com/yc-oss/api): community-maintained YC company directory used as a discovery feed.
- [Peak XV portfolio](https://www.peakxv.com/our-companies): official investor directory used for India company discovery; role location is checked independently.
- [Greenhouse Job Board API](https://developers.greenhouse.io/job-board.html), [Lever Postings API](https://github.com/lever/postings-api), [Ashby public postings](https://developers.ashbyhq.com/docs/public-job-posting-api), [SmartRecruiters Posting API](https://developers.smartrecruiters.com/docs/posting-api).
- [GitHub Pages custom workflows](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages).

Code is MIT licensed. Company job text, trademarks, email addresses and third-party data remain subject to their respective owners' rights and terms.
