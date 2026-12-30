from __future__ import annotations
import json
import subprocess
import sys
from lxml import html
from backend.app.config import DISABLE_BROWSER


def needs_browser(body:bytes,enabled:bool)->bool:
    if not enabled or DISABLE_BROWSER:return False
    sample=body[:2_000_000].decode('utf-8','ignore').lower()
    try:
        root=html.fromstring(body);visible_text=len(root.text_content())
        empty_panels=False
        for panel in root.xpath('//*[@role="tabpanel"]|//*[@role="region"]|//*[contains(translate(@class,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz"),"tab-pane")]'):
            if len(' '.join(panel.itertext()).strip())<25:empty_panels=True;break
        for control in root.xpath('//*[@aria-controls]'):
            panel_id=control.get('aria-controls');panels=root.xpath('//*[@id=$target]',target=panel_id) if panel_id else []
            if panels and len(' '.join(panels[0].itertext()).strip())<25:empty_panels=True;break
    except Exception:visible_text=0;empty_panels=False
    script_present='<script' in sample
    app_shell=any(marker in sample for marker in ('id="root"','id="app"','__next','data-reactroot','ng-version','nuxt'))
    interactive_markers=('role="tab"','role="tabpanel"','aria-controls','tab-pane','data-toggle="tab"','data-bs-toggle="tab"','aria-expanded')
    empty_tabs=empty_panels or (any(marker in sample for marker in interactive_markers) and visible_text<400)
    return script_present and ((app_shell and visible_text<800) or empty_tabs)


def render_page(url,timeout=18):
    result=subprocess.run([sys.executable,'-m','backend.app.services.dynamic_page',url],capture_output=True,text=True,timeout=timeout)
    payload=json.loads(result.stdout or '{}')
    if result.returncode or payload.get('error'):raise RuntimeError(payload.get('error') or result.stderr[-500:] or 'Browser rendering failed')
    return payload
