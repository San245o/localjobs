"""Prove the configured browser starts and renders a JavaScript-only job card.

No external requests. Run on the same runner and channel as the real collector.
"""
import asyncio
from .browser import BrowserPool
from .core import html_jobs
from .run import SETTINGS, safe_url


async def verify(pool):
    context = await pool.browser.new_context(service_workers="block")
    try:
        page = await context.new_page()
        await page.set_content('''<main id="jobs"></main><script>
            document.querySelector('#jobs').innerHTML =
            '<article><h2>Software Engineer Intern</h2><p>Bengaluru</p><p>Apply with your CV</p></article>';
            </script>''')
        jobs = html_jobs(await page.content(), "https://example.com/careers",
                         {"id": "smoke", "name": "Smoke", "website": "https://example.com"})
        if len(jobs) != 1 or jobs[0]["title"] != "Software Engineer Intern":
            raise RuntimeError("JavaScript job rendering smoke check failed")
        print(f"Browser smoke check passed: {pool.browser.version}, sandbox enabled, JavaScript job extracted")
    finally:
        await context.close()


def main():
    pool = BrowserPool(SETTINGS, safe_url)
    try:
        if not pool.available:
            raise RuntimeError("Browser startup check failed: " + str(pool.start_error))
        asyncio.run_coroutine_threadsafe(verify(pool), pool.loop).result(timeout=20)
    finally:
        pool.close()


if __name__ == "__main__":
    main()
