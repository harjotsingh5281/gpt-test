"""GBLC public (not paid-waitlist) TCF Canada computer availability, Jan–Feb 2027."""
import json
import os
import re
import shutil
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from monitor import api, create_issue, CARD, PILL, TIME, DEADLINE, MONTHS, CheckError

URL = "https://gblc.ca/en/book-now/choose-date?test=6"
TZ = ZoneInfo("America/Toronto")
START, END = date(2027, 1, 1), date(2027, 2, 28)
STATE_TITLE = "[GBLC TCF Jan–Feb 2027] Public availability history and state"
MARKER = "GBLC_JAN_FEB_2027_STATE_V1:"

def stamp():
    return datetime.now(TZ).isoformat(timespec="seconds")

def parse(body, buttons, today):
    if not re.search(r"\bTCF Canada\s*[-–]\s*Computer\b", body, re.I):
        raise CheckError("TCF Canada Computer selection not verified")
    cards = list(CARD.finditer(body))
    if not cards:
        raise CheckError("No recognizable examination cards; availability unknown")
    pills = {}
    for button in buttons:
        m = PILL.fullmatch(" ".join(button.split()))
        if m:
            key = (MONTHS[m["month"].lower()], int(m["day"]))
            pills[key] = max(pills.get(key, 0), int(m["seats"]))
    slots = {}
    for i, m in enumerate(cards):
        day = date(int(m["year"]), MONTHS[m["month"].lower()], int(m["day"]))
        if not max(START,today) <= day <= END or int(m["seats"]) <= 0:
            continue
        segment = body[m.end():cards[i+1].start() if i+1 < len(cards) else len(body)]
        if not (re.search(r"\bToronto\b", segment, re.I) and re.search(r"\bComputer\b", segment, re.I)):
            continue
        # A positive waitlist count is not a public seat. Only Select on Book Now qualifies.
        if not re.search(r"(?m)^\s*Select\s*$", segment, re.I):
            raise CheckError(f"{day}: positive computer session lacks Select")
        if re.search(r"(?im)^\s*(?:Join Waitlist|in waitlist)\s*$", segment):
            raise CheckError(f"{day}: unexpected waitlist content on public booking card")
        dl = DEADLINE.search(segment)
        if not dl:
            raise CheckError(f"{day}: session lacks a verified registration deadline")
        deadline = date(int(dl[3]), MONTHS[dl[2].lower()], int(dl[1]))
        if deadline < today:
            continue
        if pills.get((day.month,day.day),0) <= 0:
            raise CheckError(f"{day}: public seat count not confirmed by date pill")
        start = TIME.search(segment.split("Expected Result Date:",1)[0])
        if not start:
            raise CheckError(f"{day}: group time not verified")
        time = " ".join(start.group().upper().split())
        key = f"{day}|{time}"
        slots[key] = {"date":str(day), "time":time, "seats":int(m["seats"]), "deadline":str(deadline)}
    # A date pill with positive slots and no matching computer session may mean partial loading.
    for (month,day), count in pills.items():
        if month not in (1,2) or not count:
            continue
        try:
            exam = date(2027,month,day)
        except ValueError:
            raise CheckError("Invalid calendar pill")
        # Once the usual registration cutoff is reached, the card deadline is authoritative.
        if max(START,today) <= exam <= END and exam > today+timedelta(days=4):
            if not any(s["date"]==str(exam) for s in slots.values()):
                raise CheckError(f"{exam}: positive date pill lacks public session card")
    return slots, len(cards)

def scan():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, **({"channel":"chrome"} if shutil.which("google-chrome") else {}))
        ctx = browser.new_context(locale="en-CA", timezone_id="America/Toronto")
        try:
            page = ctx.new_page()
            response = page.goto(URL, wait_until="domcontentloaded", timeout=35000)
            if not response or response.status >= 400:
                raise CheckError("GBLC HTTP " + str(response.status if response else "unknown"))
            if "/book-now/choose-date" not in page.url:
                raise CheckError("Unexpected page or redirect; do not treat as availability")
            page.wait_for_function("() => document.body.innerText.includes('Group Test Time')", timeout=25000)
            # The calendar and individual cards may hydrate separately.
            page.wait_for_function("() => Array.from(document.querySelectorAll('button')).some(b => /\\d+\\s+Slots?\\s*$/i.test(b.innerText.trim()))", timeout=10000)
            body = page.locator("body").inner_text()
            buttons = page.locator("button").all_inner_texts()
            # Non-eligible public-page cards are not alerts; write only public diagnostic text on parser errors.
            try:
                return parse(body, buttons, datetime.now(TZ).date())
            except CheckError:
                print("Public page sample:",repr(body[:2500]),flush=True)
                print("Date buttons:",repr([x for x in buttons if "Slots" in x][:20]),flush=True)
                raise
        finally:
            ctx.close()
            browser.close()

def state_get():
    for page in range(1,21):
        items = api("GET",f"/issues?state=all&per_page=100&page={page}")
        for item in items:
            if item["title"]==STATE_TITLE and "pull_request" not in item:
                body = (item.get("body") or "").split(MARKER,1)
                if len(body)!=2:
                    raise CheckError("Invalid GBLC history issue")
                return item["number"], json.loads(body[1])
        if len(items)<100:
            return None, {"open":{}, "ever":[], "failures":0, "reported":False}
    raise CheckError("History issue search limit reached")

def state_save(number, state):
    body = ("Read-only GB Language Centre Toronto public computer-based TCF Canada, Jan 1–Feb 28, 2027.\n"
            "Public availability only; paid waitlist offers are not visible to this monitor. "
            "Toronto timestamps are observations, not actual release times. Do not edit machine state.\n\n"
            +MARKER+json.dumps(state,sort_keys=True,ensure_ascii=False))
    if number is None:
        return api("POST","/issues",{"title":STATE_TITLE,"body":body})["number"]
    api("PATCH",f"/issues/{number}",{"body":body})
    return number

def line(slot):
    lead = (date.fromisoformat(slot["date"])-datetime.now(TZ).date()).days
    return f"- **{slot['date']} at {slot['time']}** — {slot['seats']} publicly shown seat(s); exam in {lead} calendar day(s); registration cutoff {slot['deadline']}"

def self_test():
    body = """Choose Date
TCF Canada - Computer
TCF Canada
Group Test Time
2
Group Test Time
THU 11 Feb 2027
02:00 PM
-
05:00 PM
Toronto
Computer
Expected Result Date:
Thu 25 Feb 2027
CAD $452
Select
Registration Deadline:
SUN 07 Feb 2027
TCF Canada
Group Test Time
4
Group Test Time
TUE 02 Mar 2027
10:00 AM
Toronto
Computer
Select
Registration Deadline:
FRI 26 Feb 2027"""
    buttons=["Feb 11\nTHU\n2 Slots","Mar 02\nTUE\n4 Slots"]
    slots,n=parse(body,buttons,date(2026,12,25))
    assert n==2 and list(slots)==["2027-02-11|02:00 PM"]
    assert slots["2027-02-11|02:00 PM"]["deadline"]=="2027-02-07"
    assert parse(body,buttons,date(2027,2,8))[0]=={}
    try:
        parse(body.replace("Select","Join Waitlist",1),buttons,date(2026,12,25))
    except CheckError:
        pass
    else:
        raise AssertionError("Waitlist must not alert")
    print("GBLC parser tests passed",flush=True)

def main():
    if "--self-test" in sys.argv:
        self_test()
        return
    if datetime.now(TZ).date()>END:
        print("Window ended; no website request.")
        return
    if os.environ.get("DRY_RUN")=="1":
        slots,cards=scan()
        print(f"DRY RUN: {cards} cards, {len(slots)} public sessions: {json.dumps(slots)}",flush=True)
        return
    number,state=state_get()
    # Reduce load when the site is unavailable; no attempts to bypass restrictions.
    if state.get("failures",0)>=3 and state.get("last_failed"):
        age=(datetime.now(TZ)-datetime.fromisoformat(state["last_failed"])).total_seconds()
        if age<300:
            print("Cooling down after repeated failures; previous state retained.")
            return
    try:
        slots,cards=scan()
    except Exception as exc:
        state["failures"]=state.get("failures",0)+1
        state["last_failed"]=stamp()
        if state["failures"]>=3 and not state.get("reported"):
            create_issue("[GBLC TCF Jan–Feb 2027] Monitoring needs attention",
                f"Three consecutive failed public calendar checks. Prior availability retained as unknown, not full.\n\n{str(exc)[:500]}\n\n{URL}")
            state["reported"]=True
        state_save(number,state)
        raise
    old=state.get("open",{})
    ever=set(state.get("ever",[]))
    added=sorted(set(slots)-set(old))
    removed=sorted(set(old)-set(slots))
    initial=not state.get("baseline")
    recovered=bool(state.get("failures"))
    print(f"{stamp()} | cards={cards} | public available={len(slots)} | new={len(added)} | gone={len(removed)}",flush=True)
    if added:
        highlights="\n".join(line(slots[k])+(" (reopened)" if k in ever else " (first observed)") for k in added)
        all_slots="\n".join(line(slots[k]) for k in sorted(slots))
        link=create_issue(f"[GBLC TCF JAN–FEB SLOT] {len(added)} new/reopened; {len(slots)} public sessions",
            f"Detected at **{stamp()}** (Toronto). Public Book Now only, not private waitlist offers.\n\n"
            + ("Initial snapshot of already-available sessions, not evidence of new release.\n\n" if initial else "")
            +"### New or reopened\n"+highlights+"\n\n### All publicly available January–February sessions\n"+all_slots
            +f"\n\n[Book manually]({URL}). Availability can change; no seat is reserved.")
        print("SLOT ALERT:",link,flush=True)
    # Persist latest counts for accurate historical context, while reporting only session transitions.
    if initial or added or removed or recovered:
        events=[f"**{stamp()} — Toronto time**",f"Public available sessions: {len(slots)}; examination cards inspected: {cards}."]
        if initial:
            events.append("Initial baseline (not proven release times).")
        if recovered:
            events.append("Recovered after errors; observation gap possible.")
        events.extend(line(slots[k])+(" — reopened" if k in ever else " — first observed") for k in added)
        events.extend(line(old[k])+" — no longer publicly observed" for k in removed)
        state.update(open=slots,ever=sorted(ever|set(slots)),baseline=True,failures=0,reported=False,last_change=stamp())
        number=state_save(number,state)
        api("POST",f"/issues/{number}/comments",{"body":"\n\n".join(events)})
    elif old != slots:
        state.update(open=slots)
        state_save(number,state)
    if slots:
        print("Public session details:",json.dumps(slots,sort_keys=True),flush=True)

if __name__=="__main__":
    main()
