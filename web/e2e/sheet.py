"""Open a run, then the top break, and screenshot the detail sheet."""
import sys
from playwright.sync_api import sync_playwright
from shoot import BASE, OUT, USERS

role, theme, run = sys.argv[1], sys.argv[2], sys.argv[3]
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.add_init_script(f"localStorage.setItem('onerecon.theme', '{theme}')")
    page.goto(BASE + "/login")
    page.get_by_label("Username").fill(USERS[role][0]); page.get_by_label("Password").fill(USERS[role][1])
    page.get_by_role("button", name="Sign in").click(); page.wait_for_url(BASE + "/")
    page.goto(f"{BASE}/runs/{run}"); page.wait_for_load_state("networkidle")
    page.locator("tr[tabindex='0']").first.click()
    page.get_by_role("dialog").wait_for(); page.wait_for_load_state("networkidle"); page.wait_for_timeout(800)
    page.screenshot(path=str(OUT / f"break-sheet-{role}-{theme}.png"))
    print("errors:", errs or "none")
    b.close()
