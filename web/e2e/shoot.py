"""Screenshot pages of the running app: python e2e/shoot.py <role> <theme> <path> [<path> ...]"""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"
USERS = {"investigator": ("investigator1", "investigator-pass-1"), "approver": ("approver1", "approver-pass-1")}
OUT = Path(__file__).parent / "shots"


def main(role, theme, *paths, width=1440, height=900):
    OUT.mkdir(exist_ok=True)
    errors = []
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        ctx = b.new_context(viewport={"width": width, "height": height}, color_scheme=theme)
        page = ctx.new_page()
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script(f"localStorage.setItem('onerecon.theme', '{theme}')")
        page.goto(BASE + "/login")
        if "login" in paths:
            page.screenshot(path=str(OUT / f"login-{theme}.png"))
        u, pw = USERS[role]
        page.get_by_label("Username").fill(u)
        page.get_by_label("Password").fill(pw)
        page.get_by_role("button", name="Sign in").click()
        page.wait_for_url(BASE + "/")
        for path in paths:
            if path == "login":
                continue
            page.goto(BASE + path)
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(600)
            name = (path.strip("/").replace("/", "_") or "dashboard") + f"-{role}-{theme}.png"
            page.screenshot(path=str(OUT / name), full_page=True)
            print("shot", name)
        b.close()
    print("console errors:", errors or "none")


if __name__ == "__main__":
    main(*sys.argv[1:])
