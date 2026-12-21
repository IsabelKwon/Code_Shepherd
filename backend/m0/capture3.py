import os
import sys, io, time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
from playwright.sync_api import sync_playwright

OUT = "D:/Code-Shepherd/presentation/neo4j_graph.png"

# Aura credentials
AURA_URL  = os.environ.get("AURA_URL", "")
AURA_USER = os.environ.get("AURA_USER", "")
AURA_PASS = os.environ.get("AURA_PASS", "")
QUERY     = "MATCH (n)-[r]->(m) RETURN n, r, m LIMIT 500"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1400, "height": 900})
    page.goto("http://localhost:7474/browser/", timeout=10000)
    time.sleep(3)

    # Click the Connect to instance link (find it directly if there is no modal yet)
    for sel in [
        "button:has-text('Connect to instance')",
        "a:has-text('Connect to instance')",
        "button:has-text('Connect')",
    ]:
        btn = page.query_selector(sel)
        if btn and btn.is_visible():
            btn.click()
            time.sleep(1.5)
            break

    # Fill in the connection form — change Protocol to neo4j+s
    proto = page.query_selector("select, [data-testid='protocol-selector']")
    if proto:
        proto.select_option("neo4j+s://")
        time.sleep(0.5)

    # URL field
    url_field = page.query_selector("input[placeholder*='localhost'], input[name*='url'], input[name*='host']")
    if url_field:
        url_field.triple_click()
        url_field.type(AURA_URL)
        print(f"URL entered: {AURA_URL}")

    # Username
    user_field = page.query_selector("input[name='username'], input[placeholder*='neo4j'], input[aria-label*='user' i]")
    if user_field:
        user_field.triple_click()
        user_field.type(AURA_USER)

    # Password
    pass_field = page.query_selector("input[type='password']")
    if pass_field:
        pass_field.triple_click()
        pass_field.type(AURA_PASS)
        print("Password entered")

    page.screenshot(path="D:/Code-Shepherd/presentation/neo4j_before_connect.png")

    # Connect button
    connect_btn = page.query_selector("button:has-text('Connect')")
    if connect_btn:
        connect_btn.click()
        print("Connect clicked")
        time.sleep(6)  # Wait for the Aura connection

    page.screenshot(path="D:/Code-Shepherd/presentation/neo4j_after_connect.png")
    print("Screenshot saved after connecting")

    # Run the query
    editor = page.query_selector(".cm-content")
    if editor:
        editor.click()
        page.keyboard.press("Control+A")
        page.keyboard.type(QUERY)
        page.keyboard.press("Control+Enter")
        print("Running the query")
        time.sleep(8)

    # Graph tab
    for sel in ["button:has-text('Graph')", "[aria-label='Graph']"]:
        b = page.query_selector(sel)
        if b and b.is_visible():
            b.click()
            time.sleep(2)
            break

    page.screenshot(path=OUT)
    print(f"Final capture: {OUT}")
    browser.close()
