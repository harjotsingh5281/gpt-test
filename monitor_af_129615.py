"""Read-only monitor for Alliance Francaise Toronto activity 129615."""
import json
import os
import re
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

from monitor import api, create_issue

URL = "https://anc.ca.apm.activecommunities.com/aftoronto/activity/search/detail/129615?onlineSiteId=0&from_original_cui=true"
DEADLINE = date(2026, 11, 30)
STATE_TITLE = "[AF TCF 129615] Internal state"
MARKER = "AF_TCF_129615_STATE:"
TZ = ZoneInfo("America/Toronto")


def classify(body, buttons):
    # Validate the particular activity, not menu links or other exams.
    text = " ".join(body.split())
    if not all(re.search(pattern, text, re.I) for pattern in (
        r"E-TCF\s+CANADA\s*-\s*4 modules",
        r"SCTCFC111226-MS",
        r"Dec\s+11,\s+2026",
        r"4261\s+Sherwoodtowne",
    )):
        raise RuntimeError("Target exam identity not verified")
    full_message = bool(re.search(r"course is full", text, re.I))
    blocked = bool(re.search(r"(registration (?:is |has )?(?:closed|ended|not open)|registration (?:has )?not (?:started|begun)|enrollment (?:is )?closed|not available for online registration|course is cancelled|wait\s*list)", text, re.I))
    enroll = [b for b in buttons if b["visible"] and re.search(r"^Enroll Now$", b["text"].strip(), re.I)]
    if len(enroll) != 1:
        raise RuntimeError("Expected exactly one visible Enroll Now button")
    b = enroll[0]
    label = b["label"].strip()
    full_label = bool(re.search(r"\bfull\b", label, re.I))
    # In the observed full page, the button label is "Full undefined".
    if full_message or full_label:
        return "FULL"
    if blocked:
        return "CLOSED_OR_WAITLIST"
    if b["disabled"] or re.search(r"\b(closed|unavailable|disabled|wait\s*list|not open)\b", label, re.I):
        return "CLOSED_OR_WAITLIST"
    # Positive evidence: the actual visible, enabled enrollment control
    # with neither the known full message nor a blocking status/label.
    return "OPEN"


def scan():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(locale="en-CA", timezone_id="America/Toronto")
        page = context.new_page()
        try:
            resp = page.goto(URL, wait_until="domcontentloaded", timeout=30000)
            if not resp or resp.status >= 400:
                raise RuntimeError(f"Booking page HTTP {resp.status if resp else 'unknown'}")
            page.wait_for_function("() => document.body.innerText.includes('SCTCFC111226-MS')", timeout=25000)
            page.get_by_role("button", name=re.compile(r"Enroll Now|Full undefined", re.I)).first.wait_for(state="visible", timeout=10000)
            # Allow client-side registration state to finish loading.
            page.wait_for_timeout(1500)
            body = page.locator("body").inner_text()
            buttons = page.locator("button").evaluate_all(
                """els => els.map(e => ({text: e.innerText || '', label: e.getAttribute('aria-label') || '',
                disabled: e.disabled || e.getAttribute('aria-disabled') === 'true',
                visible: !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length)}))"""
            )
            return classify(body, buttons)
        finally:
            context.close()
            browser.close()


def load_state():
    issues = api("GET", "/issues?state=all&per_page=100")
    for i in issues:
        if i["title"] == STATE_TITLE and "pull_request" not in i:
            payload = (i.get("body") or "").split(MARKER, 1)
            if len(payload) != 2:
                raise RuntimeError("Invalid AF monitor state")
            return i["number"], json.loads(payload[1].strip())
    return None, {"status": "UNKNOWN", "failures": 0, "reported": False}


def save_state(number, state):
    body = "Automated availability state. Please do not edit.\n\n" + MARKER + json.dumps(state, sort_keys=True)
    if number:
        api("PATCH", f"/issues/{number}", {"body": body})
    else:
        api("POST", "/issues", {"title": STATE_TITLE, "body": body})


def selftest():
    body = "E-TCF CANADA - 4 modules Exam* Fall 2 - 2026|#SCTCFC111226-MS Dec 11, 2026 4261 Sherwoodtowne blvd"
    def button(label="", disabled=False):
        return [{"text": "Enroll Now", "label": label, "disabled": disabled, "visible": True}]
    assert classify(body + " We're sorry, but this Course is full.", button("Full undefined", True)) == "FULL"
    assert classify(body, button("Full undefined")) == "FULL"
    assert classify(body, button("Enroll Now")) == "OPEN"
    assert classify(body, button("Enroll Now", True)) == "CLOSED_OR_WAITLIST"
    assert classify(body + " Registration is closed", button("Enroll Now")) == "CLOSED_OR_WAITLIST"
    try:
        classify("Unrelated page", button("Enroll Now"))
    except RuntimeError:
        pass
    else:
        raise AssertionError("Wrong exam must not alert")
    try:
        classify(body, [])
    except RuntimeError:
        pass
    else:
        raise AssertionError("Missing enrollment control must not alert")
    print("Parser self-tests passed (observed full and synthetic open/closed states).")


def main():
    if "--self-test" in sys.argv:
        selftest()
        return
    if datetime.now(TZ).date() > DEADLINE:
        print("Registration deadline passed; no booking page request.")
        return
    if os.environ.get("DRY_RUN") == "1":
        print("DRY RUN:", scan(), "(no issue or state changes)")
        return
    number, state = load_state()
    try:
        status = scan()
    except Exception as exc:
        state["failures"] = state.get("failures", 0) + 1
        if state["failures"] >= 3 and not state.get("reported"):
            create_issue("[AF TCF 129615] Monitoring needs attention",
                         "Three consecutive checks could not verify the exam page. Previous availability state retained.\n\n"
                         + str(exc)[:350] + "\n\n" + URL)
            state["reported"] = True
        save_state(number, state)
        raise
    print("Verified activity 129615:", status, flush=True)
    if status == "OPEN" and state.get("status") != "OPEN":
        link = create_issue("[AF TCF SLOT] Dec 11, 2026 - Mississauga registration appears open",
                            "**E-TCF CANADA - 4 modules**\n\n"
                            "- December 11, 2026, 10 AM–5 PM (Toronto time)\n"
                            "- 4261 Sherwoodtowne Blvd, Mississauga\n"
                            "- $400 CAD; reference SCTCFC111226-MS\n"
                            "- Enroll Now appears enabled; no full/closed signal detected.\n\n"
                            "**Book manually:** " + URL + "\n\n"
                            "Seat count is not shown. Availability may change; no seat is reserved.")
        print("SLOT ALERT:", link)
    new = {"status": status, "failures": 0, "reported": False}
    if number is None or new != state:
        save_state(number, new)


if __name__ == "__main__":
    main()
