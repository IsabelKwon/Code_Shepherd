import os
import sys, io, time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
from playwright.sync_api import sync_playwright

OUT_CANCEL = "D:/Code-Shepherd/presentation/neo4j_cancel.png"
OUT_CONN   = "D:/Code-Shepherd/presentation/neo4j_connected.png"
OUT_GRAPH  = "D:/Code-Shepherd/presentation/neo4j_graph.png"

PASSWORD = os.environ.get("NEO4J_PASSWORD", "")
QUERY = "MATCH (n)-[r]->(m) RETURN n, r, m LIMIT 500"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1400, "height": 900})
    page.goto("http://localhost:7474/browser/", timeout=10000)
    time.sleep(3)

    # Press Cancel to check the background session
    cancel_btn = page.query_selector("button:has-text('Cancel')")
    if cancel_btn:
        cancel_btn.click()
        time.sleep(2)
        page.screenshot(path=OUT_CANCEL)
        print("Screenshot saved after Cancel:", OUT_CANCEL)

    # Try the password
    for pwd in [PASSWORD]:
        # If there is no connection form, already connected
        modal = page.query_selector("input[type='password']")
        if not modal:
            print("Already connected — running the query")
            break

        print("  Trying the password")
        page.fill("input[type='password']", pwd)
        page.click("button:has-text('Connect')")
        time.sleep(2.5)

        # Confirm the connection succeeded (success if the modal is gone)
        modal2 = page.query_selector("input[type='password']")
        if not modal2 or not modal2.is_visible():
            print("  Connected")
            page.screenshot(path=OUT_CONN)
            break
        # Clear the password field on failure
        page.fill("input[type='password']", "")

    # Run the query
    time.sleep(1)
    page.screenshot(path=OUT_CONN)
    
    # Find the CodeMirror editor
    editor = page.query_selector(".CodeMirror-code, [data-testid='cypher-editor'] .cm-content, .cm-content")
    if editor:
        editor.click()
        time.sleep(0.3)
        # Clear existing content and type the query
        page.keyboard.press("Control+A")
        page.keyboard.type(QUERY)
        time.sleep(0.5)
        page.keyboard.press("Control+Enter")
        print("Query executed")
        time.sleep(5)

    # Click the Graph tab (if present)
    for sel in ["button:has-text('Graph')", "[data-testid='cypherResultGraph']", ".graph-tab"]:
        btn = page.query_selector(sel)
        if btn and btn.is_visible():
            btn.click()
            time.sleep(1.5)
            break

    page.screenshot(path=OUT_GRAPH)
    print(f"Graph capture: {OUT_GRAPH}")

    browser.close()
