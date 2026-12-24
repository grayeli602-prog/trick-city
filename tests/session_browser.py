"""Run python tests/session_browser.py with websocket-client installed.
Uses Edge on Windows or CHROME_PATH pointing to a Chromium browser.
Serve only this checkout on loopback and use a disposable browser profile.
"""

import tempfile
import json, time, subprocess, os, threading, http.server, websocket, http.client
from pathlib import Path

os.environ["NO_PROXY"] = "127.0.0.1,localhost"


class Static(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self.send_error(405)

    def do_GET(self):
        if ".." in self.path or "%" in self.path:
            return self.send_error(404)
        if self.path.split("?")[0] not in (
            "/",
            "/index.html",
            "/manifest.webmanifest",
        ) and not self.path.startswith(("/js/", "/css/", "/icons/")):
            return self.send_error(404)
        return super().do_GET()


root = Path(__file__).resolve().parents[1]
os.chdir(root)
temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
profile = Path(temp.name)
browser = os.environ.get(
    "CHROME_PATH", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
)
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Static)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = "http://127.0.0.1:%d/" % server.server_port
proc = subprocess.Popen(
    [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--disable-background-networking",
        "--no-first-run",
        "--no-default-browser-check",
        "--remote-debugging-port=0",
        "--user-data-dir=" + str(profile),
        "about:blank",
    ],
    cwd=profile,
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
)
try:
    for _ in range(120):
        if (profile / "DevToolsActivePort").exists():
            break
        time.sleep(0.05)
    port = int((profile / "DevToolsActivePort").read_text().splitlines()[0])
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    conn.request("GET", "/json/list")
    page = next(p for p in json.load(conn.getresponse()) if p["type"] == "page")
    ws = websocket.create_connection(
        page["webSocketDebuggerUrl"], suppress_origin=True, timeout=8
    )
    seq = 0

    def send(method, **params):
        global seq
        seq += 1
        ws.send(json.dumps(dict(id=seq, method=method, params=params)))
        while True:
            msg = json.loads(ws.recv())
            if msg.get("id") == seq:
                if "error" in msg:
                    raise Exception(msg["error"])
                return msg.get("result", {})

    def js(s):
        r = send("Runtime.evaluate", expression=s, returnByValue=True)
        if "exceptionDetails" in r:
            raise ValueError(r["exceptionDetails"]["text"])
        return r["result"].get("value")

    def wait(s):
        for i in range(120):
            try:
                if js(s):
                    return
            except Exception:
                pass
            time.sleep(0.04)
        raise Exception((s, js("document.body.innerText.slice(0,100)")))

    def click(css):
        wait("!!document.querySelector(" + json.dumps(css) + ")")
        x, y = js(
            "(()=>{let b=document.querySelector("
            + json.dumps(css)
            + ");b.scrollIntoView({block:'center'});let r=b.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})()"
        )
        for t in ["mousePressed", "mouseReleased"]:
            send(
                "Input.dispatchMouseEvent",
                type=t,
                x=x,
                y=y,
                button="left",
                clickCount=1,
            )

    def load(reload=False):
        if reload:
            js("window.beforeReload=true")
            send("Page.reload", ignoreCache=True)
        else:
            send("Page.navigate", url=url)
        wait(
            "!window.beforeReload && document.readyState==='complete' && document.querySelectorAll('.orb').length===32"
        )
        click(".sk-open")
        wait("!!document.querySelector('#session:popover-open')")

    send("Network.enable")
    send("Network.setBlockedURLs", urls=["https://*"])
    send("Page.enable")
    send(
        "Page.addScriptToEvaluateOnNewDocument",
        source="document.addEventListener('click',e=>{if(e.target.matches('#session button[type=reset]'))window.trustedReset=e.isTrusted},true)",
    )
    print(js("navigator.userAgent"), flush=True)
    empty = [dict(name="", done=False)] * 3
    fields = "Array.from(document.querySelectorAll('.sk-task'),r=>({name:r.querySelector('[type=text]').value,done:r.querySelector('[type=checkbox]').checked}))"
    saved = "JSON.parse(localStorage.getItem('skatehq.session.v1'))"
    for width in [375, 1440]:
        send(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=812 if width == 375 else 900,
            deviceScaleFactor=1,
            mobile=False,
        )
        load()
        for run in range(2):
            expected = []
            for i in range(3):
                name = "Demo " + str(run) + " " + str(i)
                row = ".sk-task:nth-of-type(%d) " % (i + 1)
                click(row + "input[type=text]")
                send("Input.insertText", text=name)
                if i != run:
                    click(row + "input[type=checkbox]")
                expected.append(dict(name=name, done=i != run))
            assert js(fields) == expected and js(saved) == expected
            load(True)
            assert js(fields) == expected
            click("#session button[type=reset]")
            wait("window.trustedReset===true")
            assert js("window.trustedReset") and js(fields) == empty
            stored = js(saved)
            load(True)
            print(
                width,
                run + 1,
                "trusted click; cleared storage:",
                stored in (None, empty),
                "blank after reload:",
                js(fields) == empty,
                flush=True,
            )
            assert stored in (None, empty) and js(fields) == empty
finally:
    try:
        ws.send(json.dumps(dict(id=9999, method="Browser.close")))
    except Exception:
        pass
    server.shutdown()
    server.server_close()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.terminate()
        proc.wait()
    temp.cleanup()
