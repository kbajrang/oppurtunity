"""Bounded, opt-in browser renderer for pages whose static HTML is insufficient."""
import json
import ipaddress
import os
import socket
import sys
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from backend.app.config import USER_AGENT

MAX_INTERACTIONS=int(os.environ.get('WEBMAP_MAX_INTERACTIONS','20'))
LOAD_TIMEOUT_MS=int(os.environ.get('WEBMAP_PAGE_LOAD_TIMEOUT_MS','12000'))
DOM_WAIT_MS=int(os.environ.get('WEBMAP_DYNAMIC_WAIT_MS','1500'))
MAX_HTML_CHARS=int(os.environ.get('WEBMAP_MAX_PAGE_CHARS','2000000'))


def render(url):
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        context=browser.new_context(user_agent=USER_AGENT,accept_downloads=False)
        page=context.new_page()
        page.set_default_timeout(1500)
        def protect(route):
            parsed=urlsplit(route.request.url);host=parsed.hostname;scheme=parsed.scheme.lower()
            if route.request.resource_type in ('image','media','font'):
                route.abort();return
            if scheme not in ('http','https','about'):
                route.abort();return
            if scheme in ('http','https') and not host:
                route.abort();return
            if host and os.environ.get('WEBMAP_TEST_ALLOW_PRIVATE_HOSTS')!='1':
                try:addresses={entry[4][0] for entry in socket.getaddrinfo(host,None)}
                except OSError:route.abort();return
                if any(not ipaddress.ip_address(address).is_global for address in addresses):route.abort();return
            route.continue_()
        page.route('**/*',protect)
        page.goto(url,wait_until='domcontentloaded',timeout=LOAD_TIMEOUT_MS)
        try:page.wait_for_load_state('networkidle',timeout=DOM_WAIT_MS)
        except Exception:pass
        try:page.wait_for_timeout(DOM_WAIT_MS)
        except Exception:pass
        # Expand only semantic content controls; never click generic form buttons.
        inspect_interactive=os.environ.get('WEBMAP_INSPECT_INTERACTIVE','1')=='1'
        if inspect_interactive:page.evaluate('''() => { for (const d of document.querySelectorAll('details')) d.open = true; }''')
        interactions=0
        tabs=page.locator('[role="tab"],[data-bs-toggle="tab"],[data-toggle="tab"]') if inspect_interactive else page.locator('never-match-selector')
        for i in range(min(tabs.count(),MAX_INTERACTIONS)):
            tab=tabs.nth(i)
            try:
                tag=tab.evaluate('(el)=>el.tagName.toLowerCase()');button_type=tab.get_attribute('type') or 'button';href=tab.get_attribute('href') or ''
                if tag=='button' and (button_type=='submit' or tab.evaluate('(el)=>Boolean(el.closest("form"))')):continue
                if tag=='a' and not href.startswith('#'):continue
                if tab.is_visible():tab.click(timeout=750);interactions+=1
            except Exception:continue
        remaining=MAX_INTERACTIONS-interactions
        accordions=page.locator('[aria-expanded="false"],[data-bs-toggle="collapse"],[data-toggle="collapse"]') if inspect_interactive else page.locator('never-match-selector')
        for i in range(min(accordions.count(),remaining)):
            control=accordions.nth(i)
            try:
                tag=control.evaluate('(el)=>el.tagName.toLowerCase()')
                role=control.get_attribute('role')
                cls=(control.get_attribute('class') or '').lower()
                button_type=control.get_attribute('type') or 'button'
                in_form=control.evaluate('(el)=>Boolean(el.closest("form"))')
                safe=(tag=='summary' or ((tag=='button' or role in ('button','tab')) and button_type!='submit' and not in_form) or any(k in cls for k in ('accordion','collapse','expand','dropdown','menu-toggle')))
                if safe and control.is_visible():control.click(timeout=750);interactions+=1
            except Exception:continue
        try:page.evaluate('window.scrollTo(0,document.body.scrollHeight)');page.wait_for_timeout(250)
        except Exception:pass
        content=page.content()[:MAX_HTML_CHARS]
        context.close();browser.close()
        return {'html':content,'interaction_count':interactions,'final_url':page.url}

if __name__=='__main__':
    try:print(json.dumps(render(sys.argv[1])))
    except Exception as exc:
        print(json.dumps({'error':str(exc)}));sys.exit(2)
