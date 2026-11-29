"""Optional, bounded browser fallback for permitted public employer pages.

One browser per run; isolated contexts, read-only network requests, no login or
challenge bypass. Only recognized public ATS endpoints become persistent leads.
"""
import asyncio
import os
import re
import threading
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from .core import same_domain

CDNS = {"cdn.jsdelivr.net", "unpkg.com", "cdnjs.cloudflare.com", "static.cloudflareinsights.com"}
ASSETS = {"script", "stylesheet"}
DATA_TYPES = {"document", "xhr", "fetch"}


def dynamic_candidate(markup):
    soup = BeautifulSoup(markup, "html.parser")
    return bool(soup.select_one('script[src], script[type="module"], #__next, #app, #root, [data-reactroot]'))


def api_board_url(url):
    """Translate only known public board endpoints, never arbitrary API URLs."""
    p = urlparse(url)
    if p.scheme != "https" or p.username or p.password or p.port not in (None, 443):
        return None
    host = p.hostname or ""
    rules = {
        "boards-api.greenhouse.io": (r"/v1/boards/([\w-]+)/jobs(?:/[\w-]+)?/?", "https://boards.greenhouse.io/{}"),
        "api.lever.co": (r"/v0/postings/([\w-]+)(?:/[\w-]+)?/?", "https://jobs.lever.co/{}"),
        "api.eu.lever.co": (r"/v0/postings/([\w-]+)(?:/[\w-]+)?/?", "https://jobs.eu.lever.co/{}"),
        "api.ashbyhq.com": (r"/posting-api/job-board/([\w-]+)/?", "https://jobs.ashbyhq.com/{}"),
        "api.smartrecruiters.com": (r"/v1/companies/([\w-]+)/postings(?:/[\w-]+)?/?", "https://jobs.smartrecruiters.com/{}"),
        "www.workable.com": (r"/api/accounts/([\w-]+)/?", "https://apply.workable.com/{}"),
    }
    if host in rules:
        pattern, template = rules[host]
        m = re.fullmatch(pattern, p.path)
        return template.format(m[1]) if m else None
    if re.fullmatch(r"[a-z0-9-]+\.recruitee\.com", host) and p.path.rstrip("/") == "/api/offers":
        return "https://" + host
    if re.fullmatch(r"[a-z0-9-]+\.pinpointhq\.com", host) and p.path == "/postings.json":
        return "https://" + host
    return None


def permitted_request(url, method, kind, website):
    try:
        p = urlparse(url)
        if method != "GET" or p.scheme not in ("http", "https") or not p.hostname or p.username or p.password or p.port not in (None, 80, 443):
            return False
        if kind not in ASSETS | DATA_TYPES:
            return False
        return same_domain(url, website) or (kind in ASSETS and p.hostname in CDNS) or (kind in {"xhr", "fetch"} and bool(api_board_url(url)))
    except ValueError:
        return False


class BrowserPool:
    def __init__(self, settings, validate_url):
        self.settings = settings
        self.validate_url = validate_url
        self.lock = threading.Lock()
        self.attempted = self.rendered = self.failed = 0
        self.start_error = None
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.browser = self.playwright = None
        try:
            asyncio.run_coroutine_threadsafe(self._start(), self.loop).result(timeout=35)
        except Exception as e:
            self.start_error = str(e)[:180] or type(e).__name__
            self.close()

    async def _start(self):
        from playwright.async_api import async_playwright
        self.playwright = await async_playwright().start()
        # Keep Chromium's own sandbox enabled. A runner that cannot provide it
        # gracefully falls back to the static crawler.
        env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "DISPLAY", "PLAYWRIGHT_BROWSERS_PATH"}}
        channel = self.settings.get("browser_channel")
        options = {"channel": channel} if channel else {}
        self.browser = await self.playwright.chromium.launch(headless=True, chromium_sandbox=True, env=env, timeout=25000, **options)
        self.slots = asyncio.Semaphore(max(1, self.settings.get("browser_workers", 3)))

    @property
    def available(self):
        return self.browser is not None and not self.start_error

    def render(self, url, website, client):
        """Return (markup, final URL, recognized board URLs) or None on budget exhaustion."""
        if not self.available:
            return None
        with self.lock:
            if self.attempted >= self.settings.get("browser_pages_per_run", 50):
                return None
            self.attempted += 1
        try:
            result = asyncio.run_coroutine_threadsafe(self._render(url, website, client), self.loop).result()
            with self.lock:
                self.rendered += 1
            return result
        except Exception:
            with self.lock:
                self.failed += 1
            raise

    async def _render(self, url, website, client):
        async with self.slots:
            return await asyncio.wait_for(self._page(url, website, client), self.settings.get("browser_page_seconds", 20))

    async def _page(self, url, website, client):
        context = await self.browser.new_context(
            user_agent=self.settings["user_agent"], service_workers="block",
            accept_downloads=False, java_script_enabled=True)
        board_urls = set()
        request_count = 0
        policy_lock = asyncio.Lock()
        async def handle(route):
            nonlocal request_count
            req = route.request
            request_count += 1
            if request_count > self.settings.get("browser_requests_per_page", 80) or not permitted_request(req.url, req.method, req.resource_type, website):
                await route.abort()
                return
            response = None
            try:
                # Recheck DNS and robots before each actual network request.
                async with policy_lock:
                    await asyncio.to_thread(self.validate_url, req.url)
                    origin, delay = await asyncio.to_thread(client.policy, req.url)
                    if req.resource_type in DATA_TYPES:
                        import time
                        await asyncio.sleep(max(0, delay - (time.monotonic() - client.last_request.get(origin, 0))))
                        client.last_request[origin] = time.monotonic()
                # Do not follow redirects: each redirect must pass the same policy.
                # Aborting them is conservative and avoids browser-side redirect bypass.
                response = await route.fetch(max_redirects=0, max_retries=0, timeout=5000)
                if not 200 <= response.status < 300:
                    await route.abort()
                    return
                if int(response.headers.get("content-length", "0") or 0) > 5_000_000:
                    await route.abort()
                    return
                body = await response.body()
                if len(body) > 5_000_000:
                    await route.abort()
                    return
                lead = api_board_url(req.url)
                if lead:
                    board_urls.add(lead)
                await route.fulfill(response=response, body=body)
            except Exception:
                try:
                    await route.abort()
                except Exception:
                    pass
            finally:
                if response:
                    await response.dispose()
        try:
            await context.route("**/*", handle)
            async def block_socket(ws):
                await ws.close()
            await context.route_web_socket("**/*", block_socket)
            page = await context.new_page()
            response = await page.goto(url, wait_until="domcontentloaded", timeout=self.settings.get("browser_navigation_ms", 12000))
            if not response or not response.ok or not same_domain(page.url, website):
                raise ValueError("Browser page unavailable or redirected outside employer site")
            await page.wait_for_timeout(self.settings.get("browser_settle_ms", 1800))
            # A single explicitly job-related pagination click; never submit forms.
            more = page.get_by_role("button", name=re.compile(r"^(?:load|show|view) more (?:jobs|positions|openings|companies)$", re.I))
            if await more.count() == 1 and await more.is_visible():
                try:
                    await more.click(timeout=1200, no_wait_after=True)
                    await page.wait_for_timeout(800)
                except Exception:
                    pass
            if not same_domain(page.url, website):
                raise ValueError("Browser navigation left employer site")
            markup = await page.content()
            if len(markup) > 5_000_000:
                raise ValueError("Rendered document too large")
            return markup, page.url, sorted(board_urls)
        finally:
            await context.close()

    def stats(self):
        return {"enabled": True, "available": self.available, "attempted": self.attempted,
                "rendered": self.rendered, "failed": self.failed, "start_error": self.start_error,
                "channel": self.settings.get("browser_channel") or "chromium"}

    async def _stop(self):
        try:
            if self.browser:
                await self.browser.close()
        finally:
            if self.playwright:
                await self.playwright.stop()

    def close(self):
        if self.loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(self._stop(), self.loop).result(timeout=10)
            except Exception:
                pass
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join(timeout=5)
        self.browser = None
