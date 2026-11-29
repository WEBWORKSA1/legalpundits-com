#!/usr/bin/env python3
"""Weekly external-link health check for LegalPundits.com.

Scans the built HTML for outbound links (excluding auto-fed news headlines and
individual videos), requests each one, and writes data/link-health.json.
Runs inside the auto-refresh workflow; skips if checked in the last 7 days
unless FORCE_LINK_CHECK=1.
"""
import datetime as dt
import json
import os
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "link-health.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36 LegalPunditsLinkCheck/1.0"
NOW = dt.datetime.now(dt.timezone.utc)
SKIP_HOSTS = ("fonts.googleapis.com", "fonts.gstatic.com", "pagead2.googlesyndication.com", "legalpundits.com",
              "i.ytimg.com", "www.youtube-nocookie.com")
# Hosts verified to return 404 to datacenter/bot traffic while serving real browsers normally.
BOT_404_HOSTS = ("consumer.ftc.gov",)


def recent():
    if os.environ.get("FORCE_LINK_CHECK") == "1" or not OUT.exists():
        return False
    try:
        last = dt.datetime.fromisoformat(json.loads(OUT.read_text())["checked"])
        return (NOW - last).days < 7
    except Exception:
        return False


def collect():
    news = json.loads((ROOT / "data" / "news.json").read_text()).get("items", []) if (ROOT / "data" / "news.json").exists() else []
    fed = {n["link"] for n in news}
    links = {}
    for page in ROOT.rglob("*.html"):
        if ".git" in page.parts:
            continue
        rel = str(page.relative_to(ROOT))
        for url in re.findall(r'href="(https?://[^"#]+)', page.read_text(encoding="utf-8")):
            if url in fed or any(h in url for h in SKIP_HOSTS):
                continue
            links.setdefault(url, set()).add(rel)
    return links


def check(url):
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, method=method, headers={"User-Agent": UA, "Accept": "text/html,*/*"})
            with urllib.request.urlopen(req, timeout=25) as r:
                return url, r.status, r.geturl()
        except urllib.error.HTTPError as e:
            if method == "HEAD" and e.code in (403, 404, 405, 429, 500, 501, 503):
                continue
            return url, e.code, ""
        except Exception as e:
            if method == "HEAD":
                continue
            return url, 0, type(e).__name__
    return url, 0, "unknown"


def main():
    if recent():
        print("Link check ran within 7 days; skipping.")
        return
    links = collect()
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(check, sorted(links)))
    ok, blocked, broken = [], [], []
    for url, status, info in results:
        rec = {"url": url, "status": status, "info": info, "pages": sorted(links[url])[:5]}
        if 200 <= status < 400:
            ok.append(url)
        elif status in (401, 403, 405, 406, 429, 999) or (status == 404 and any(h in url for h in BOT_404_HOSTS)):
            blocked.append(rec)  # usually bot protection; page works in a browser
        else:
            broken.append(rec)
    OUT.write_text(json.dumps({"checked": NOW.isoformat(timespec="minutes"), "total": len(results), "ok": len(ok),
                               "blocked_by_bot_protection": blocked, "broken": broken}, indent=1), encoding="utf-8")
    print(f"checked {len(results)}: ok {len(ok)}, bot-blocked {len(blocked)}, broken {len(broken)}")
    for b in broken:
        print("BROKEN", b["status"], b["url"], b["info"])


if __name__ == "__main__":
    main()
