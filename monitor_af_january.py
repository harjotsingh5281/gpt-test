"""Read-only Alliance Francaise Toronto January–February 2027 TCF Canada monitor."""
import json
import os
import re
import sys
import shutil
from datetime import date, datetime
from zoneinfo import ZoneInfo
from urllib.parse import urljoin, urlparse

from monitor import api, create_issue

TZ = ZoneInfo("America/Toronto")
START, END = date(2027, 1, 1), date(2027, 2, 28)
URL = ("https://anc.ca.apm.activecommunities.com/aftoronto/activity/search?"
       "days_of_week=0000000&activity_select_param=0&activity_category_ids=30"
       "&date_before=2027-02-28&date_after=2027-01-01"
       "&site_ids=1&site_ids=5&site_ids=4&site_ids=3&site_ids=6&site_ids=2&viewMode=list")
DETAIL = "https://anc.ca.apm.activecommunities.com/aftoronto/activity/search/detail/"
LEGACY_STATE_TITLE = "[AF TCF Jan 2027] Availability history and state"
STATE_TITLE = "[AF TCF Jan–Feb 2027] Availability history and state"
MARKER = "AF_JAN_STATE_V1:"
TITLE = re.compile(r"\bE-TCF\s+CANADA\s*[-–]\s*4 modules\b", re.I)
CODE = re.compile(r"\bSCTCFC\d{6}(?:-[A-Z0-9]+)?\b", re.I)
DATE = re.compile(r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(\d{1,2}),?\s+(20\d{2})\b", re.I)
MONTHS = {m: i for i,m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
CLOSED = re.compile(r"\b(?:course is full|registration (?:is |has )?(?:closed|ended|not open)|registration (?:has )?not (?:started|begun)|enrollment (?:is )?closed|not available for online registration|course is cancelle?d|wait\s*list)\b", re.I)
PARENT = ".activity-search-results > .activity-container"
EXPIRED = "Registration window ended; no public page request."

def stamp():
    return datetime.now(TZ).isoformat(timespec="seconds")

def exam_date(code):
    m = re.search(r"SCTCFC(\d{2})(\d{2})(\d{2})", code, re.I)
    if not m:
        raise RuntimeError("Unrecognized TCF activity code")
    day, month, year = map(int, m.groups())
    return date(2000+year, month, day)

def dates(text):
    return {date(int(m[3]), MONTHS[m[1][:3].lower()], int(m[2])) for m in DATE.finditer(text)}

def classify(body, buttons, code, day):
    if not TITLE.search(body) or code.lower() not in body.lower() or day not in dates(body):
        raise RuntimeError("Detail page exam identity not verified: " + code)
    if CLOSED.search(body):
        return "FULL_OR_CLOSED"
    eligible = [b for b in buttons if b["visible"] and re.fullmatch(r"Enroll Now", b["text"].strip(), re.I)]
    if len(eligible) != 1:
        raise RuntimeError("Expected one visible enrollment control for " + code)
    b = eligible[0]
    if b["disabled"] or re.search(r"\b(full|closed|unavailable|disabled|wait\s*list|not open)\b", b["label"], re.I):
        return "FULL_OR_CLOSED"
    return "OPEN"

def scan():
    from playwright.sync_api import sync_playwright
    today = datetime.now(TZ).date()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, **({"channel":"chrome"} if shutil.which("google-chrome") else {}))
        ctx = browser.new_context(locale="en-CA", timezone_id="America/Toronto")
        page = ctx.new_page()
        try:
            resp = page.goto(URL, wait_until="domcontentloaded", timeout=35000)
            if not resp or resp.status >= 400:
                raise RuntimeError("Listing HTTP " + str(resp.status if resp else "unknown"))
            page.locator(".activity-results-header__total").wait_for(timeout=30000)
            page.wait_for_function("() => /Jan(?:uary)?\\s+1,?\\s+2027\\s*[-–]\\s*Feb(?:ruary)?\\s+28,?\\s+2027/i.test(document.body.innerText)", timeout=15000)
            total_text = page.locator(".activity-results-header__total").inner_text()
            m = re.search(r"Found\s+(\d+)\s+matching", total_text, re.I)
            if not m:
                raise RuntimeError("Result count not verified: " + total_text)
            total = int(m[1])
            if total > 50:
                raise RuntimeError("Unexpected number of groups; refuse excessive requests")
            groups = page.locator(PARENT)
            if total:
                groups.first.wait_for(timeout=15000)
            for _ in range(6):
                n = groups.count()
                if n == total:
                    break
                if n > total:
                    raise RuntimeError("Result count changed during scan")
                groups.last.scroll_into_view_if_needed()
                page.wait_for_function("(n) => document.querySelectorAll('.activity-search-results > .activity-container').length > n", arg=n, timeout=10000)
            if groups.count() != total:
                raise RuntimeError(f"Incomplete list: {groups.count()}/{total}")
            candidates = {}
            for i in range(total):
                group = groups.nth(i)
                if not TITLE.search(group.inner_text()):
                    raise RuntimeError("Unexpected group under verified TCF filter")
                if re.search(r"\bNo sub-activities\b", group.inner_text(), re.I):
                    continue
                expand = group.get_by_role("link", name=re.compile(r"View sub-courses\s*\(\d+\)", re.I))
                expected = None
                if expand.count():
                    label = expand.first.inner_text()
                    aria = expand.first.get_attribute("aria-label") or ""
                    mm = re.search(r"\((\d+)\)", label + " " + aria)
                    if not mm:
                        raise RuntimeError("Sub-course count unavailable")
                    expected = int(mm[1])
                    expand.first.click(timeout=10000)
                links = group.locator("a[href*='/Activity_Search/'], a[href*='/activity/search/detail/']")
                if expected:
                    links.first.wait_for(timeout=15000)
                    for _ in range(15):
                        if links.count() >= expected:
                            break
                        page.wait_for_timeout(300)
                records = links.evaluate_all("""els => els.map(a => {
                    const c = a.closest('.activity-card') || a.parentElement;
                    return {href:a.href, title:a.innerText, text:c.innerText};
                })""")
                records = [r for r in records if TITLE.search(r["title"])]
                if not records or (expected is not None and len({r["href"] for r in records}) < expected):
                    raise RuntimeError("Group has neither verified no-sub-activities nor complete exam cards")
                for r in records:
                    code = CODE.search(r["text"])
                    if not code:
                        # A broader group may contain several cards; never guess their identities.
                        raise RuntimeError("No exam reference on session card")
                    code = code.group().upper()
                    if len(set(x.upper() for x in CODE.findall(r["text"]))) != 1:
                        raise RuntimeError("Ambiguous reference on session card")
                    day = exam_date(code)
                    if not START <= day <= END or day < today:
                        continue
                    if day not in dates(r["text"]):
                        raise RuntimeError("Session date not verified against reference " + code)
                    u = urlparse(r["href"])
                    ident = re.search(r"/(?:Activity_Search/[^/]+/|activity/search/detail/)(\d+)/?$", u.path, re.I)
                    if not ident or u.hostname not in ("ca.apm.activecommunities.com","anc.ca.apm.activecommunities.com"):
                        raise RuntimeError("Invalid activity link")
                    aid = ident[1]
                    candidates[aid] = {"date":str(day), "code":code, "url":DETAIL+aid+"?onlineSiteId=0&from_original_cui=true", "card":r["text"]}
            print(f"{stamp()} | groups={total} | eligible session cards={len(candidates)}", flush=True)
            if len(candidates) > 30:
                raise RuntimeError("Unexpected session count; refuse excessive requests")
            opened = {}
            for aid, item in candidates.items():
                # Full on the actual leaf card is an explicit non-open signal.
                if re.search(r"(?im)^\s*(?:Full|Wait\s*list|Registration closed|Cancelled)\s*$", item["card"]):
                    print(f"{aid} {item['code']}: not available on listing", flush=True)
                    continue
                detail = ctx.new_page()
                try:
                    response = detail.goto(item["url"], wait_until="domcontentloaded", timeout=25000)
                    if not response or response.status >= 400:
                        raise RuntimeError("Detail page HTTP " + str(response.status if response else "unknown"))
                    detail.wait_for_function("(code) => document.body.innerText.includes(code)", arg=item["code"], timeout=20000)
                    # The known full detail also has the enrollment button (aria-label Full undefined).
                    detail.get_by_role("button", name=re.compile(r"Enroll Now|Full undefined", re.I)).first.wait_for(timeout=10000)
                    detail.wait_for_timeout(750)
                    body = detail.locator("body").inner_text()
                    buttons = detail.locator("button").evaluate_all("""els => els.map(e => ({
                        text:e.innerText || '', label:e.getAttribute('aria-label') || '',
                        disabled:e.disabled || e.getAttribute('aria-disabled') === 'true',
                        visible:!!(e.offsetWidth || e.offsetHeight || e.getClientRects().length)
                    }))""")
                    status = classify(body, buttons, item["code"], date.fromisoformat(item["date"]))
                    print(f"{aid} {item['code']}: {status}", flush=True)
                    if status == "OPEN":
                        opened[aid] = {k:v for k,v in item.items() if k != "card"}
                        # Keep the public card summary for centre/time in alerts.
                        opened[aid]["summary"] = " | ".join(x.strip() for x in item["card"].splitlines() if x.strip())[:700]
                finally:
                    detail.close()
            return opened, total, len(candidates)
        finally:
            ctx.close()
            browser.close()

def state_get():
    for page in range(1, 21):
        issues = api("GET", f"/issues?state=all&per_page=100&page={page}")
        for issue in issues:
            if issue["title"] in (STATE_TITLE, LEGACY_STATE_TITLE) and "pull_request" not in issue:
                raw = (issue.get("body") or "").split(MARKER,1)
                if len(raw) != 2:
                    raise RuntimeError("Invalid history state")
                return issue["number"], json.loads(raw[1])
        if len(issues) < 100:
            return None, {"open":{}, "ever":[], "failures":0, "reported":False}
    raise RuntimeError("History issue search limit reached")

def state_save(number, state):
    body = ("January 1–February 28, 2027, all TCF Canada four-module sessions across Alliance Française Toronto sites.\n"
            "Changes are recorded below in issue comments. Times are Toronto local time. No reservation is made.\n"
            "An opening/disappearance is an observation, not proof of a cancellation or exact release time.\n"
            "Successful unchanged checks are logged in workflow runs. This is machine state; do not edit.\n\n"
            + MARKER + json.dumps(state, sort_keys=True, ensure_ascii=False))
    if number is None:
        return api("POST", "/issues", {"title":STATE_TITLE,"body":body})["number"]
    api("PATCH",f"/issues/{number}",{"title":STATE_TITLE,"body":body})
    return number

def record(number, body):
    api("POST",f"/issues/{number}/comments",{"body":body})

def main():
    if "--self-test" in sys.argv:
        code = "SCTCFC110127-MS"
        day = date(2027,1,11)
        body = "E-TCF CANADA - 4 modules #"+code+" Jan 11, 2027"
        button = {"visible":True,"text":"Enroll Now","label":"Enroll Now","disabled":False}
        assert exam_date(code) == day
        assert START <= exam_date("SCTCFC280227-MS") <= END
        assert exam_date("SCTCFC010327-MS") > END
        assert date(2027,2,28) in dates("February 28, 2027")
        assert classify(body,[button],code,day) == "OPEN"
        assert classify(body+" Course is full",[button],code,day) == "FULL_OR_CLOSED"
        assert classify(body,[dict(button,label="Full undefined")],code,day) == "FULL_OR_CLOSED"
        assert classify(body,[dict(button,disabled=True)],code,day) == "FULL_OR_CLOSED"
        try:
            classify(body,[],code,day)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Missing button cannot be open")
        print("Parser tests passed")
        return
    if datetime.now(TZ).date() > END:
        print(EXPIRED)
        return
    dry = os.getenv("DRY_RUN") == "1"
    if dry:
        opened, groups, cards = scan()
        print("DRY RUN — no notifications:",json.dumps(opened,ensure_ascii=False))
        return
    number,state = state_get()
    # Prevent a hammering loop after repeated access failures; retry after five minutes.
    if state.get("failures",0) >= 3 and state.get("last_failed"):
        age = (datetime.now(TZ)-datetime.fromisoformat(state["last_failed"])).total_seconds()
        if age < 300:
            print("Cooling down after repeated failures; availability unchanged/unknown.")
            return
    try:
        opened, groups, cards = scan()
    except Exception as exc:
        state["failures"] = state.get("failures",0)+1
        state["last_failed"] = stamp()
        if state["failures"] >= 3 and not state.get("reported"):
            create_issue("[AF TCF Jan–Feb 2027] Monitoring failure", "Three consecutive failed scans; availability remains UNKNOWN, not full.\n\n"+str(exc)[:600]+"\n\n"+URL)
            state["reported"] = True
        state_save(number,state)
        raise
    old = state.get("open",{})
    ever = set(state.get("ever",[]))
    added = sorted(set(opened)-set(old),key=lambda k:opened[k]["date"])
    removed = sorted(set(old)-set(opened),key=lambda k:old[k]["date"])
    initial = not state.get("baseline")
    scope_changed = state.get("scope_end") != END.isoformat()
    recovered = bool(state.get("failures"))
    print(f"{stamp()} | available={len(opened)} | newly observed={len(added)} | no longer observed={len(removed)}",flush=True)
    def line(k, data):
        slot = data[k]
        return f"- **{slot['date']}** — {slot['code']} — [registration page]({slot['url']})"
    if added:
        lines = [line(k,opened) + (" (reopened)" if k in ever else " (first observed)") for k in added]
        all_lines = [line(k,opened)+"\n  "+opened[k]["summary"] for k in sorted(opened,key=lambda k:opened[k]["date"])]
        link = create_issue(f"[AF TCF JAN–FEB SLOT] {len(added)} new or reopened; {len(opened)} available",
            f"Observed at **{stamp()}** (Toronto time).\n\n### New or reopened\n"+"\n".join(lines)
            +"\n\n### All observed available January–February sessions\n"+"\n".join(all_lines)
            +"\n\n[January–February calendar]("+URL+")\n\nAvailability may change; book manually. No seat reserved.")
        print("ALERT:",link)
    if initial or added or removed or recovered or scope_changed:
        event = [f"**{stamp()} — Toronto time**", f"Groups: {groups}; session cards: {cards}; observed available: {len(opened)}."]
        if initial:
            event.append("Initial successful baseline.")
        if scope_changed:
            event.append("Monitoring window extended through February 28, 2027; first observations of February do not establish when the slots were released.")
        if recovered:
            event.append("Recovered after failed checks; transition timing may be less precise.")
        event.extend(line(k,opened)+(" — reopened" if k in ever else " — first observed available") for k in added)
        event.extend(line(k,old)+" — no longer observed available" for k in removed)
        state.update(open=opened,ever=sorted(ever|set(opened)),baseline=True,scope_end=END.isoformat(),failures=0,reported=False,last_change=stamp())
        number = state_save(number,state)
        record(number,"\n\n".join(event))

if __name__ == "__main__":
    main()
