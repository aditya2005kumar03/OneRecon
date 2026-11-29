"""End-to-end check of the React UI against a running, seeded OneRecon (see README section 9).

    python web/e2e/check.py            # needs: uvicorn on :8000, seeded data, demo users, headless Chrome

Exercises real flows in both roles and fails loudly on any step or browser error:
deep links, maker-checker (submit, approve, reject with and without comment), workflow creation with
file upload, AI mapping and save, rules CRUD and test, user management, audit verification, copilot,
theme switching. Screenshots of every screen in light and dark go to web/e2e/shots/.
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

BASE = "http://127.0.0.1:8000"
INV = ("investigator1", "investigator-pass-1")
APP = ("approver1", "approver-pass-1")
DATA = Path(__file__).resolve().parents[2] / "datasets" / "OneRecon_DataSet" / "Current Data" / "august"
OUT = Path(__file__).parent / "shots"
CHROME = "/usr/bin/google-chrome"
errors: list[str] = []
steps = 0


def step(name: str):
    global steps
    steps += 1
    print(f"  {steps:2d}. {name}")


def login(page: Page, who: tuple[str, str]):
    page.goto(BASE + "/login")
    page.get_by_label("Username").fill(who[0])
    page.get_by_label("Password").fill(who[1])
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("heading", name="Reconciliation dashboard")).to_be_visible()


def toast(page: Page, text: str | re.Pattern):
    expect(page.locator("[data-sonner-toast]").filter(has_text=text).first).to_be_visible(timeout=15000)


def shot(page: Page, name: str):
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)


def open_break_with_status(page: Page, run: int, status_label: str):
    page.goto(f"{BASE}/runs/{run}")
    page.get_by_label("Status").select_option(label=status_label)
    page.wait_for_load_state("networkidle")
    expect(page.locator("tr[tabindex='0']").first).to_contain_text(status_label)
    page.locator("tr[tabindex='0']").first.click()
    expect(page.get_by_role("dialog")).to_be_visible()
    return page.get_by_role("dialog")


def cleanup():
    """Remove leftovers from an interrupted earlier run (workflow name must be unique)."""
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    tok = c.post("/api/auth/login", json={"username": INV[0], "password": INV[1]}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    for w in c.get("/api/workflows", headers=h).json():
        if w["name"] == "E2E check workflow":
            c.delete(f"/api/workflows/{w['id']}", headers=h)


def resolve_ids():
    """Run and workflow ids of the seeded August and scenario workflows (no hard-coded ids)."""
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    tok = c.post("/api/auth/login", json={"username": INV[0], "password": INV[1]}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    wfs = {w["name"]: w for w in c.get("/api/workflows", headers=h).json()}
    aug, scen = wfs["GL-MA-FA August 2026"], wfs.get("GL-MA-FA August 2026 (FA re-keyed)")
    sugg = None
    if scen:
        rid = scen["last_run"]["id"]
        off = 0
        while sugg is None:
            pg = c.get(f"/api/runs/{rid}/breaks?status=OPEN&category=MISSING_RECORD&limit=1000&offset={off}", headers=h).json()
            sugg = next((b for b in pg["items"] if (b.get("suggested_match") or {}).get("side") == "anchor"), None)
            off += 1000
            if off >= pg["total"]:
                break
    return aug["id"], aug["last_run"]["id"], aug["last_run"]["run_no"], (scen or {}).get("last_run", {}).get("id"), sugg


def run():
    try:
        _run()
    except Exception:
        for pg in _pages:
            try:
                pg.screenshot(path=str(OUT / "failure.png"), full_page=True)
            except Exception:
                pass
        raise


_pages: list = []


def _run():
    cleanup()
    aug_wf, aug_run, aug_no, scen_run, sugg = resolve_ids()
    OUT.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])

        def new_page() -> Page:
            pg = browser.new_context(viewport={"width": 1440, "height": 950}, accept_downloads=True).new_page()
            _pages.insert(0, pg)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            pg.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))
            return pg

        # ---------------------------------------------------------------- investigator
        page = new_page()
        step("unauthenticated deep link redirects to sign-in, then back")
        page.goto(f"{BASE}/runs/{aug_run}")
        expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
        page.get_by_label("Username").fill(INV[0]); page.get_by_label("Password").fill("wrong-password")
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("alert")).to_contain_text("Invalid username or password")
        page.get_by_label("Password").fill(INV[1]); page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("heading", name=re.compile(rf"Run #{aug_no}"))).to_be_visible()

        step("page refresh on a deep link keeps the page")
        page.reload()
        expect(page.get_by_text("Transactions fully reconciled")).to_be_visible()

        step("investigator submits a break with the AI cause")
        dlg = open_break_with_status(page, aug_run, "Open")
        code = dlg.locator("div.num").first.inner_text()
        dlg.get_by_role("button", name="Keep AI cause and submit").click()
        toast(page, "Cause submitted for approval")

        step("override needs a written cause; then submits")
        dlg = open_break_with_status(page, aug_run, "Open")
        code2 = dlg.locator("div.num").first.inner_text()
        dlg.get_by_role("button", name="Override and submit").click()
        expect(dlg.get_by_role("alert")).to_contain_text("Write the cause")
        dlg.get_by_label("Your own cause").fill("MA booked the amount in cents instead of dollars")
        dlg.get_by_role("button", name="Override and submit").click()
        toast(page, "Cause submitted for approval")

        step("bulk: select two open breaks, keep AI cause")
        page.goto(f"{BASE}/runs/{aug_run}")
        page.get_by_label("Status").select_option(label="Open")
        page.wait_for_load_state("networkidle")
        expect(page.locator("tr[tabindex='0']").first).to_contain_text("Open")
        page.locator("tr[tabindex='0']").nth(0).get_by_role("checkbox").check()
        page.locator("tr[tabindex='0']").nth(1).get_by_role("checkbox").check()
        expect(page.get_by_text("2 selected")).to_be_visible()
        page.get_by_role("button", name="Keep AI cause").click()
        toast(page, re.compile(r"2 submitted"))

        sugg_code = None
        if scen_run and sugg:
            step("scenario run: matching panel, chart and table views")
            page.goto(f"{BASE}/runs/{scen_run}")
            panel = page.locator("section").filter(has=page.get_by_role("heading", name="Matching beyond the key"))
            expect(panel).to_be_visible()
            expect(panel.get_by_text(re.compile(r"leftovers recovered")).last).to_be_visible()
            expect(panel.get_by_role("img", name=re.compile(r"^FA:"))).to_be_visible()
            panel.get_by_role("button", name="Show as table").click()
            expect(panel.get_by_role("row", name="FA")).to_be_visible()
            shot(page, "10-matching-panel")

            step("investigator accepts a suggested match")
            page.get_by_label("Search breaks").fill(sugg["key"]); page.keyboard.press("Enter")
            page.wait_for_load_state("networkidle")
            page.locator("tr[tabindex='0']").filter(has_text=sugg["code"]).first.click()
            dlg = page.get_by_role("dialog")
            expect(dlg.get_by_text("Possibly the same transaction")).to_be_visible()
            expect(dlg.get_by_label("Field evidence")).to_contain_text("evidence")
            dlg.get_by_role("button", name="Accept suggested match and submit").click()
            toast(page, "Submitted for approval")
            sugg_code = sugg["code"]

        step("dashboard, workflow steps, lineage, copilot screenshots (light)")
        page.goto(BASE + "/"); shot(page, "01-dashboard-light")
        for s in ("sources", "mapping", "rules", "outbound", "run", "history"):
            page.goto(f"{BASE}/workflows/{aug_wf}/{s}"); page.wait_for_load_state("networkidle"); shot(page, f"02-workflow-{s}-light")
        page.goto(f"{BASE}/workflows/{aug_wf}/lineage"); shot(page, "03-lineage-light")
        page.get_by_label("Transaction key").fill("C154539CE5BD5197"); page.get_by_role("button", name="Trace").click()
        expect(page.get_by_text("Breaks on this transaction")).to_be_visible()

        step("copilot answers and links breaks")
        page.goto(BASE + "/copilot")
        page.get_by_role("button", name="Why does MA not match GL?").click()
        expect(page.get_by_text(re.compile(r"Why MA does not match GL", re.I)).first).to_be_visible(timeout=20000)
        shot(page, "04-copilot-light")

        step("create a workflow, add two file sources and upload GL and FA")
        page.goto(BASE + "/")
        page.get_by_role("button", name="New workflow").click()
        page.get_by_role("button", name="Create workflow").click()
        expect(page.get_by_text("Give the workflow a name.")).to_be_visible()
        page.get_by_label("Name").fill("E2E check workflow")
        page.get_by_label("Reconciliation period").fill("2026-08")
        page.get_by_role("button", name="Create workflow").click()
        page.wait_for_url(re.compile(r"/workflows/\d+/sources"))
        wf_url = page.url
        for name, file in (("GL", "gl_report_202608.xml"), ("FA", "fa_report_202608.csv")):
            page.get_by_role("button", name="Add data source").first.click()
            page.get_by_role("dialog").get_by_label("Name").fill(name)
            page.get_by_role("button", name="Add source").click()
            toast(page, f"{name} added")
            card = page.locator("section").filter(has=page.get_by_role("heading", name=name, exact=True))
            with page.expect_file_chooser() as fc:
                card.get_by_role("button", name="Upload file").click()
            fc.value.set_files(str(DATA / file))
            toast(page, f"{name} loaded")
        shot(page, "05-new-workflow-sources")

        step("review validation and give the go-ahead where needed")
        for name in ("GL", "FA"):
            card = page.locator("section").filter(has=page.get_by_role("heading", name=name, exact=True))
            btn = card.get_by_role("button", name=re.compile("Review validation|Validation report"))
            label = btn.inner_text()
            btn.click()
            dlg = page.get_by_role("dialog")
            expect(dlg.get_by_role("heading", name=f"Validation review: {name}")).to_be_visible()
            if "Review" in label:
                dlg.get_by_role("button", name="Give go-ahead").click()
                expect(dlg.get_by_role("alert")).to_contain_text("Add a comment")  # errors need a reason
                dlg.get_by_label("Reviewer comment").fill("Checked with the source teams: known outliers and late postings")
                dlg.get_by_role("button", name="Give go-ahead").click()
                toast(page, "approved for processing")
            else:
                dlg.get_by_role("button", name="Close").first.click()

        step("AI maps the fields; link by clicking, undo, save")
        page.goto(wf_url.replace("/sources", "/mapping"))
        expect(page.get_by_text("AI mapping suggested")).to_be_visible(timeout=30000)
        expect(page.get_by_text("Mapped groups")).to_be_visible()
        groups_before = page.locator("tbody tr").filter(has=page.get_by_label("Group name")).count()
        page.locator(".react-flow__node").filter(has_text="Description").first.click()   # GL.Description
        page.locator(".react-flow__node").filter(has_text="Country").last.click()        # FA.Country joins its group
        expect(page.get_by_text("Unsaved changes")).to_be_visible()
        page.get_by_role("button", name="Undo").click()
        expect(page.locator("tbody tr").filter(has=page.get_by_label("Group name"))).to_have_count(groups_before)
        page.get_by_role("button", name="Save mapping").click()
        toast(page, re.compile("Mapping saved|Saved with"))
        shot(page, "06-new-workflow-mapping")

        step("delete the e2e workflow")
        page.goto(BASE + "/")
        page.get_by_role("button", name="Delete E2E check workflow").click()
        page.get_by_role("dialog").get_by_role("button", name="Delete workflow").click()
        toast(page, "Workflow deleted")
        expect(page.get_by_text("E2E check workflow")).to_have_count(0)

        step("rules: create, test, delete")
        page.goto(BASE + "/rules")
        page.get_by_role("button", name="New rule").click()
        dlg = page.get_by_role("dialog")
        dlg.get_by_label("Code").fill("R99"); dlg.get_by_label("Field").fill("Amount")
        dlg.get_by_label("Type").select_option("RANGE"); dlg.get_by_label("Parameter").fill("0,50000")
        dlg.get_by_label("Message").fill("Amount must be at most 50,000")
        dlg.get_by_role("button", name="Save rule").click()
        toast(page, "Rule saved")
        page.get_by_role("button", name="Test R99").click()
        page.get_by_role("dialog").get_by_role("button", name="Run test").click()
        expect(page.get_by_role("dialog").get_by_text(re.compile(r"rows (fail|pass)"))).to_be_visible()
        page.get_by_role("dialog").get_by_role("button", name="Close").first.click()
        page.get_by_role("button", name="Delete R99").click()
        page.get_by_role("dialog").get_by_role("button", name="Delete rule").click()
        toast(page, "R99 deleted")

        step("audit: verify chain integrity")
        page.goto(BASE + "/audit")
        page.get_by_role("button", name="Verify integrity").click()
        expect(page.get_by_text(re.compile(r"Chain intact"))).to_be_visible()
        shot(page, "07-audit-light")

        step("dark theme toggle persists across pages")
        page.get_by_role("button", name="Switch to dark theme").click()
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        for path, name in (("/", "dashboard"), (f"/runs/{aug_run}", "run"), (f"/workflows/{aug_wf}/mapping", "mapping"), ("/breaks", "workbench")):
            page.goto(BASE + path); page.wait_for_timeout(500); shot(page, f"08-{name}-dark")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        page.get_by_role("button", name="Switch to light theme").click()

        step("sign out ends the session")
        page.get_by_role("button", name="Sign out").click()
        expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
        page.goto(BASE + "/breaks")
        expect(page.get_by_role("heading", name="Sign in")).to_be_visible()

        # ---------------------------------------------------------------- approver
        page = new_page()
        login(page, APP)
        step("approver sees the approval queue, no copilot")
        expect(page.get_by_role("link", name="AI copilot")).to_have_count(0)
        page.goto(BASE + "/breaks")
        expect(page.get_by_role("heading", name="Approval queue")).to_be_visible()
        shot(page, "09-approval-queue")

        step("approver approves the first submitted break")
        page.get_by_label("Status").select_option(label="Any status")
        page.get_by_label("Search breaks").fill(code); page.keyboard.press("Enter")
        page.wait_for_load_state("networkidle")
        page.locator("tr[tabindex='0']").filter(has_text=code).first.click()
        dlg = page.get_by_role("dialog")
        expect(dlg.get_by_text("Submitted cause")).to_be_visible()
        dlg.get_by_role("button", name="Approve").click()
        toast(page, "Break approved")

        if sugg_code:
            step("approver sees the proposed link and approves it")
            page.get_by_label("Search breaks").fill(sugg_code); page.keyboard.press("Enter")
            page.wait_for_load_state("networkidle")
            page.locator("tr[tabindex='0']").filter(has_text=sugg_code).first.click()
            dlg = page.get_by_role("dialog")
            expect(dlg.get_by_text(re.compile(r"^Links .+ in FA to "))).to_be_visible()
            dlg.get_by_role("button", name="Approve").click()
            toast(page, "Break approved")
            expect(page.get_by_role("dialog")).to_have_count(0)

        step("reject requires a comment")
        page.get_by_label("Search breaks").fill(code2); page.keyboard.press("Enter")
        page.wait_for_load_state("networkidle")
        page.locator("tr[tabindex='0']").filter(has_text=code2).first.click()
        dlg = page.get_by_role("dialog")
        dlg.get_by_role("button", name="Reject").click()
        expect(dlg.get_by_role("alert")).to_contain_text("Add a comment to reject")
        dlg.get_by_label("Comment").fill("Attach the MA booking evidence")
        dlg.get_by_role("button", name="Reject").click()
        toast(page, "sent back")

        step("users: create, deactivate")
        page.goto(BASE + "/users")
        page.get_by_role("button", name="New user").click()
        dlg = page.get_by_role("dialog")
        uname = f"e2e_{int(time.time())}"  # users can't be deleted, only deactivated, so each run makes a new one
        dlg.get_by_label("Username").fill(uname); dlg.get_by_label("Initial password").fill("short")
        dlg.get_by_role("button", name="Create user").click()
        expect(dlg.get_by_role("alert")).to_contain_text("at least 8")
        dlg.get_by_label("Initial password").fill("e2e-password-1")
        dlg.get_by_role("button", name="Create user").click()
        toast(page, f"{uname} created")
        page.locator("tr").filter(has_text=uname).get_by_role("button", name="Deactivate").click()
        toast(page, f"{uname} deactivated")
        shot(page, "10-users")

        step("the investigator sees the rejected break back in the queue")
        page = new_page()
        login(page, INV)
        page.goto(BASE + "/breaks")
        page.get_by_label("Status").select_option(label="Any status")
        page.get_by_label("Search breaks").fill(code2); page.keyboard.press("Enter")
        expect(page.locator("tr[tabindex='0']").filter(has_text=code2).get_by_text("Sent back")).to_be_visible()

        page.goto(BASE + "/login")
        shot(page, "00-login")
        browser.close()


if __name__ == "__main__":
    run()
    # step 1 signs in with a wrong password on purpose; the browser logs that 401 once
    expected = [e for e in errors if "status of 401" in e][:1]
    bad = [e for e in errors if "favicon" not in e and e not in expected]
    print(f"\n{steps} steps passed; browser errors: {len(bad)}")
    for e in bad:
        print("  ", e)
    sys.exit(1 if bad else 0)
