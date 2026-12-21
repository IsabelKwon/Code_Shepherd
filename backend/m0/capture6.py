import os
import sys, io, time, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
from playwright.sync_api import sync_playwright

AURA_URL  = os.environ.get("AURA_URL", "")
AURA_USER = os.environ.get("AURA_USER", "")
AURA_PASS = os.environ.get("AURA_PASS", "")
OUT = "D:/Code-Shepherd/presentation/neo4j_graph.png"
QUERY = "MATCH (n)-[r]->(m) RETURN n, r, m LIMIT 500"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1400, "height": 900})
    page.goto("http://localhost:7474/browser/", timeout=10000)
    time.sleep(3)

    page.screenshot(path="D:/Code-Shepherd/presentation/s6_start.png")

    # Check the protocol dropdown options
    opts = page.evaluate("""
        (() => {
            const sel = document.querySelector('select');
            if (!sel) return 'NO SELECT';
            return [...sel.options].map(o => o.value + '|' + o.text);
        })()
    """)
    print("Protocol options:", opts)

    # Select the neo4j+s option
    page.evaluate("""
        const sel = document.querySelector('select');
        if (sel) {
            const opt = [...sel.options].find(o => o.value.includes('+s') || o.text.includes('+s'));
            if (opt) {
                sel.value = opt.value;
                sel.dispatchEvent(new Event('change', {bubbles: true}));
                console.log('Protocol set to:', opt.value);
            }
        }
    """)
    time.sleep(0.5)

    # URL field - a React controlled input, so use nativeInputValueSetter
    result = page.evaluate(f"""
        (() => {{
            const allInputs = [...document.querySelectorAll('input')];
            const info = allInputs.map(i => ({{type: i.type, value: i.value, ph: i.placeholder, name: i.name}}));
            
            // Find the URL field
            const urlInput = allInputs.find(i => i.type === 'text' && (i.value.includes('localhost') || i.value.includes('7687') || i.placeholder?.includes('URI') || i.placeholder?.includes('URL')));
            
            if (urlInput) {{
                const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                setter.call(urlInput, '{AURA_URL}');
                urlInput.dispatchEvent(new Event('input', {{bubbles: true}}));
                urlInput.dispatchEvent(new Event('change', {{bubbles: true}}));
            }}
            
            return JSON.stringify(info);
        }})()
    """)
    print("Inputs:", result[:500])
    time.sleep(0.3)

    # User field
    page.evaluate(f"""
        (() => {{
            const allInputs = [...document.querySelectorAll('input')];
            const userInput = allInputs.find(i => i.type === 'text' && (i.value === 'neo4j' || i.name === 'username' || i.placeholder?.toLowerCase().includes('user')));
            if (userInput) {{
                const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                setter.call(userInput, '{AURA_USER}');
                userInput.dispatchEvent(new Event('input', {{bubbles: true}}));
            }}
        }})()
    """)
    time.sleep(0.3)

    # Password
    page.evaluate(f"""
        (() => {{
            const pw = document.querySelector('input[type="password"]');
            if (pw) {{
                const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                setter.call(pw, '{AURA_PASS}');
                pw.dispatchEvent(new Event('input', {{bubbles: true}}));
                pw.dispatchEvent(new Event('change', {{bubbles: true}}));
            }}
        }})()
    """)
    time.sleep(0.3)

    page.screenshot(path="D:/Code-Shepherd/presentation/s7_filled.png")
    print("Form filled in — screenshot saved")

    # Click precisely by data-testid
    btn = page.locator('[data-testid="connection-form-submit"]')
    btn.click(force=True)
    print("Submit clicked")
    time.sleep(10)  # Wait for the Aura connection

    page.screenshot(path="D:/Code-Shepherd/presentation/s8_after_connect.png")
    print("Screenshot after connecting")

    # Find the query editor
    editor = page.query_selector(".cm-content, .CodeMirror, [contenteditable='true']")
    if editor:
        editor.click()
        time.sleep(0.3)
        page.keyboard.press("Control+A")
        page.keyboard.type(QUERY)
        time.sleep(0.3)
        page.keyboard.press("Control+Enter")
        print("Query executed")
        time.sleep(10)
        page.screenshot(path=OUT)
        print(f"Final save: {OUT}")
    else:
        print("No editor found")
        page.screenshot(path=OUT)

    browser.close()
print("Done")
