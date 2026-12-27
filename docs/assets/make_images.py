"""Makes the pictures of the README: the banner, and the phone app with invented data. Nothing real is read.

    python docs/assets/make_images.py            (Windows; needs Chrome and the packages in requirements.txt)
"""
from __future__ import annotations

import asyncio, base64, json, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import websockets

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "brain"))
from app import App, Phones  # noqa: E402
from journal import Journal  # noqa: E402
from tools import Tool, Toolbox  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
COVER = "data:image/svg+xml," + quote('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="#123a63"/>'
                                      '<circle cx="66" cy="38" r="20" fill="#f4b860"/><path d="M0 72q25-22 50 0t50 0v28H0z" fill="#0a2036"/></svg>')


def app(folder: Path) -> tuple[App, str]:
    journal = Journal(folder / "journal.jsonl")
    journal.spent(0.0412)
    for where, words, answer in (("voice", "Plouă mâine la Cluj?", "Mâine la Cluj e posibilă o ploaie slabă după prânz, cu maxima de șase grade."),
                                 ("voice", "Pune zece minute pentru paste.", "Am pornit un cronometru de zece minute pentru paste."),
                                 ("phone", "Unde a rămas sesiunea de la site?", "Testele au trecut, iar ultimul pas a fost pagina de contact.")):
        journal.said(where, words, answer)
    spec = {"name": {"type": "string", "enum": ["Spotify", "Chrome", "Steam", "Excel", "Calculator"]}}
    toolbox = Toolbox([Tool("pc_open", "", spec, (), lambda name: "ok")])
    timers = [SimpleNamespace(id="1", name="paste", total=600), SimpleNamespace(id="2", name="ceai", total=240)]
    clock = SimpleNamespace(timers=lambda: timers, left=lambda t: 412 if t.id == "1" else 95, alarms=lambda: [
        {"id": "a", "time": "07:00", "name": "Trezirea", "days": ["mon", "tue", "wed", "thu", "fri"], "enabled": True},
        {"id": "b", "time": "09:30", "name": "", "days": ["sat"], "enabled": True}])
    music = SimpleNamespace(now=lambda: {"title": "Drumul spre mare", "artist": "Artist de probă", "art": COVER, "playing": True, "busy": False, "ad": False})
    phones = Phones(folder / "key.txt")
    made = App(phones, toolbox=toolbox, brain=SimpleNamespace(), journal=journal, clock=clock, music=music, volume=lambda: .45, connected=lambda: True, port=0)
    made.start("127.0.0.1")
    return made, f"http://127.0.0.1:{made.port}/{phones.key}/"


async def shoot(port: int, home: str) -> None:
    pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
    async with websockets.connect(next(p for p in pages if p["type"] == "page")["webSocketDebuggerUrl"], max_size=None) as tab:
        count = 0

        async def call(method: str, **params):
            nonlocal count
            count += 1
            await tab.send(json.dumps({"id": count, "method": method, "params": params}))
            while (said := json.loads(await tab.recv())).get("id") != count:
                pass
            return said.get("result", {})

        async def picture(url: str, name: str, width: int, height: int, scale: float, wait: float = 1.5) -> None:
            await call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=scale, mobile=width < 500)
            await call("Page.navigate", url="about:blank")
            await call("Page.navigate", url=url)
            await asyncio.sleep(wait)
            (HERE / name).write_bytes(base64.b64decode((await call("Page.captureScreenshot", format="png"))["data"]))
            print(name)

        await call("Page.setBypassCSP", enabled=True)                 # only here: the invented cover is not a file on the web
        await call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark"}])
        await picture((HERE / "banner.html").as_uri(), "banner.png", 1280, 400, 1.5)
        await picture((HERE / "social.html").as_uri(), "social.png", 1280, 640, 1)
        for screen, name in (("muzica", "app-music"), ("jarvis", "app-talk"), ("ceas", "app-clock"), ("pc", "app-pc")):
            await picture(f"{home}#{screen}", f"{name}.png", 390, 780, 2, 3)


def main() -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        made, home = app(Path(tmp))
        chrome = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=9377", f"--user-data-dir={tmp}/chrome", "--hide-scrollbars", "--no-first-run", "about:blank"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(3)
            asyncio.run(shoot(9377, home))
        finally:
            chrome.kill()
            chrome.wait()
            made.close()
            time.sleep(1)


if __name__ == "__main__":
    main()
