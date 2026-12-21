import os
import sys, io, time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
from playwright.sync_api import sync_playwright

AURA_URL  = os.environ.get("AURA_URL", "")
AURA_USER = os.environ.get("AURA_USER", "")
AURA_PASS = os.environ.get("AURA_PASS", "")
QUERY = "MATCH (n)-[r]->(m) RETURN n, r, m LIMIT 500"
OUT = "D:/Code-Shepherd/presentation/neo4j_graph.png"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1400, "height": 900})
    page.goto("http://localhost:7474/browser/", timeout=10000)
    time.sleep(2)
    page.screenshot(path="D:/Code-Shepherd/presentation/s1_initial.png")

    # Click Connect to instance (button inside the modal)
    page.locator("text=Connect to instance").last.click(force=True)
    time.sleep(1.5)
    page.screenshot(path="D:/Code-Shepherd/presentation/s2_form.png")
    print("Form screenshot saved")

    # Protocol dropdown
    try:
        page.select_option("select", "neo4j+s://")
    except:
        # Dropdown click approach
        page.locator("select").select_option(value="neo4j+s")
    time.sleep(0.3)

    # Change the URL field
    url_inputs = page.locator("input[type='text']").all()
    print(f"text inputs: {len(url_inputs)}")
    for inp in url_inputs:
        val = inp.input_value()
        print(f"  input val: {val!r}")
        if "localhost" in val or "7687" in val:
            inp.triple_click()
            inp.type(AURA_URL)
            print(f"  -> URL changed to {AURA_URL}")
            break

    # Username field
    all_inputs = page.locator("input").all()
    for inp in all_inputs:
        val = inp.input_value()
        tp = inp.get_attribute("type") or "text"
        print(f"  input type={tp} val={val!r}")

    page.screenshot(path="D:/Code-Shepherd/presentation/s3_filled.png")
    browser.close()
