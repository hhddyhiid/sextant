"""Record the Sextant demo against the live site, narrated from the run it records.

    python3 ops/demo.py prepare|audio|record|build|all

The narration quotes the memo's own sentences, so what is heard is what is on screen.
`prepare` warms the sixty-second cache with one run; the recording then streams a second run
that reads the same cached payloads, which is why the numbers stay identical.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
AUDIO = ROOT / "demo-audio"
SHOTS = ROOT / "docs" / "screenshots"
RAW = ROOT / "demo-raw"
PLAN = ROOT / "demo-run.json"
FFMPEG = "/workspace/.tools/ffstatic/ffmpeg-7.0.2-amd64-static/ffmpeg"
FFPROBE = "/workspace/.tools/ffstatic/ffmpeg-7.0.2-amd64-static/ffprobe"
BASE = "https://check.amerb.com/sextant"
VOICE = "en-US-AvaNeural"
MINT = "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm"   # dogwifhat


def investigate(mint: str) -> dict:
    request = urllib.request.Request(f"{BASE}/api/investigate/{mint}", headers={"User-Agent": "Sextant-demo/1.0"})
    with urllib.request.urlopen(request, timeout=240) as response:
        return json.loads(response.read().decode())


def thin_token() -> str | None:
    """The thinnest token on MoveBrief's latest trending brief, for the contrast case."""
    try:
        request = urllib.request.Request("https://check.amerb.com/movebrief/api/digest",
                                         headers={"User-Agent": "Sextant-demo/1.0"})
        with urllib.request.urlopen(request, timeout=120) as response:
            data = json.loads(response.read().decode())
    except Exception:
        return None
    rows = [t for t in data.get("tokens", []) if t.get("ok")]
    rows.sort(key=lambda t: (t.get("market") or {}).get("reserve_usd") or 1e18)
    for row in rows:
        reserve = (row.get("market") or {}).get("reserve_usd") or 0
        if 0 < reserve < 150_000:
            return row["mint"]
    return None


def approx_money(value: float | None) -> str:
    """A number that survives a few minutes of drift: 3293432 -> 'about $3.3 million'."""
    if not value:
        return "nothing"
    if value >= 1_000_000:
        return f"about ${value / 1_000_000:.1f} million"
    if value >= 10_000:
        return f"about ${round(value / 1_000) * 1_000:,.0f}"
    return f"about ${value:,.0f}"


def prepare() -> None:
    data = investigate(MINT)
    memo, run = data["memo"], data["run"]
    steps = {step["tool"]: step for step in run["steps"]}
    claims = [claim["text"] for claim in memo["claims"]]
    flags = memo["red_flags"]
    flow = steps.get("pool_flow", {})
    facts = run.get("facts") or {}
    pools_fact = facts.get("pools") or {}
    flow_fact = facts.get("pool_flow") or {}
    wallet = steps.get("wallet_profile", {})
    pools = steps.get("pools", {})
    thin_mint = thin_token()
    thin = investigate(thin_mint) if thin_mint else None
    contrast = None
    if thin:
        tmemo = thin["memo"]
        flag = (tmemo["red_flags"] or tmemo["observations"] or [""])[0]
        same = tmemo["verdict"]["label"] == memo["verdict"]["label"]
        contrast = (f"Now the same agent on the thinnest token on today's list: {tmemo['verdict']['headline']}, "
                    f"score {tmemo['verdict']['score']:.0f}. "
                    + ("Same label, a different reason: " if same else "Same six checks, a different answer: ")
                    + f"{flag} The run prints which readings produced it.")
    segments = [
        ("A wallet screen shows a Solana token's price. It cannot show you who is buying it, whether the supply can "
         "still grow, or what else the wallet behind the volume is holding. Sextant is an agent that reads all of that, "
         "and shows every step it took to get there.", "home"),
        ("Start with an address. The agent does not run a fixed script: it reads one fact, then decides what to read "
         "next, and prints that decision beside every tool call.", "start"),
        (f"Here is the first one: {pools_fact.get('pool_count', 0)} pools holding {approx_money(pools_fact.get('liquidity_usd'))}, "
         f"with {approx_money(pools_fact.get('volume_h24'))} traded in 24 hours.", "pools"),
        (f"Then the trades, and this is the number a chart never shows: about {flow_fact.get('trades', 0)} trades in "
         f"the fetched window, {approx_money(flow_fact.get('buy_usd'))} bought against "
         f"{approx_money(flow_fact.get('sell_usd'))} sold.", "flow"),
        (f"One wallet behind that much of the volume is worth a look, so it reads that wallet's other holdings, then "
         f"asks the chain itself for the supply and the authorities: {wallet.get('summary', '')}", "wallet"),
        (f"The verdict: {memo['verdict']['headline']}, score {memo['verdict']['score']:.0f} out of a hundred. "
         f"{memo['verdict']['summary']} Every number under it is checked against a reading, and the reading is printed "
         f"beside it.", "verdict"),
        ("Two things make this auditable. Each claim carries the keys of the readings that support it, and the "
         "checks panel above it lists what this run needed and what it got. Anything the agent could not establish "
         "is written down instead of guessed: the holder labels are CoinGecko's, not identities, and the deployer's "
         "history is outside this data.", "claims"),
        ("The last panel is the whole evidence set: each reading, its value, the endpoint it came from, and the second "
         "it was read. Copy a row into a spreadsheet and you can rebuild the verdict yourself.", "evidence"),
        *(([(contrast, "thin")]) if contrast else []),
        ("Sextant. Due diligence with the receipts.", "close"),
    ]
    PLAN.write_text(json.dumps({"mint": MINT, "thin_mint": thin_mint, "thin_run": (thin or {}).get("memo", {}).get("run_id"),
                                "segments": segments, "verdict": memo["verdict"],
                                "claims": claims, "flags": flags}, indent=1))
    print("verdict:", memo["verdict"]["headline"], "| steps:", len(run["steps"]))
    for text, cue in segments:
        print("-", cue, text[:90])


def segments() -> list[tuple[str, str]]:
    if not PLAN.exists():
        prepare()
    return [tuple(item) for item in json.loads(PLAN.read_text())["segments"]]


def tts(segs) -> list[float]:
    AUDIO.mkdir(parents=True, exist_ok=True)
    for old in AUDIO.glob("*.mp3"):
        old.unlink()
    durations = []
    for index, (text, _) in enumerate(segs):
        path = AUDIO / f"{index:02d}.mp3"
        import edge_tts
        asyncio.run(edge_tts.Communicate(text, VOICE, rate="-4%").save(str(path)))
        out = subprocess.run([FFPROBE, "-v", "quiet", "-print_format", "json", "-show_format", str(path)],
                             capture_output=True, text=True, check=True)
        durations.append(float(json.loads(out.stdout)["format"]["duration"]) + 0.45)
    return durations


def stamp(seconds: float) -> str:
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{int(hours):02d}:{int(minutes):02d}:{secs:06.3f}".replace(".", ".")


def wrap(text: str, width: int) -> str:
    words, lines, line = text.split(), [], ""
    for word in words:
        if len(line) + len(word) + 1 > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        lines.append(line)
    return "\n".join(lines)


def build(video: Path, durations: list[float], segs) -> None:
    listing = AUDIO / "list.txt"
    listing.write_text("\n".join(f"file '{AUDIO / f'{i:02d}.mp3'}'" for i in range(len(durations))))
    narration = AUDIO / "narration.mp3"
    subprocess.run([FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
                    "-c:a", "libmp3lame", "-q:a", "3", str(narration)], check=True, capture_output=True)
    ass = ROOT / "demo-sextant.ass"
    header = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1440\nPlayResY: 900\nWrapStyle: 0\n"
              "ScaledBorderAndShadow: yes\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, "
              "SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
              "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
              "Style: Caption,DejaVu Sans,22,&H00FFFFFF,&H00FFFFFF,&H70000000,&H70000000,0,0,0,0,100,100,0,0,3,14,0,2,"
              "110,110,24,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    events, t = [], 0.0
    for index, (text, _) in enumerate(segs):
        end = t + durations[index]
        events.append(f"Dialogue: 0,{stamp(t)},{stamp(end - 0.15)},Caption,,0,0,0,,"
                      + "\\N".join(wrap(text, 96).split("\n")))
        t = end
    ass.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    final = ROOT / "demo.mp4"
    subprocess.run([FFMPEG, "-y", "-i", str(video), "-i", str(narration), "-vf", f"ass={ass}",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", str(final)],
                   check=True, capture_output=True)
    print("final:", final, final.stat().st_size)


def main() -> None:
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    if stage == "prepare":
        prepare()
        return
    if stage == "all":
        prepare()
    segs = segments()
    durations = tts(segs)
    print("narration seconds:", round(sum(durations), 1), flush=True)
    if stage == "audio":
        return
    RAW.mkdir(exist_ok=True)
    if stage == "build":
        build(Path(json.loads((RAW / "raw.json").read_text())["video"]), durations, segs)
        return

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox"],
                                    env={**os.environ,
                                         "LD_LIBRARY_PATH": "/workspace/.libs/usr/lib/x86_64-linux-gnu"})
        context = browser.new_context(viewport={"width": 1440, "height": 900},
                                      record_video_dir=str(RAW), record_video_size={"width": 1440, "height": 900})
        page = context.new_page()
        started = time.monotonic()

        def cue(index: int) -> None:
            remaining = started + sum(durations[:index]) - time.monotonic()
            if remaining > 0:
                page.wait_for_timeout(int(remaining * 1000))

        page.goto(BASE + "/", wait_until="networkidle", timeout=120000)
        page.wait_for_timeout(400)
        cue(1)
        page.fill("#mint", MINT)
        page.screenshot(path=str(SHOTS / "1-home.png"))
        page.click("#go")
        page.wait_for_selector(".step", timeout=60000)
        cue(2)
        page.locator(".step").nth(1).scroll_into_view_if_needed()
        page.wait_for_timeout(600)
        cue(3)
        page.locator(".step").nth(2).scroll_into_view_if_needed()
        page.wait_for_timeout(600)
        cue(4)
        page.locator(".tool:text('wallet_profile')").first.scroll_into_view_if_needed()
        page.wait_for_timeout(600)
        page.wait_for_selector("#memo", timeout=90000)
        page.wait_for_timeout(400)
        cue(5)
        page.locator("#verdict").scroll_into_view_if_needed()
        page.screenshot(path=str(SHOTS / "3-verdict.png"))
        cue(6)
        page.locator(".claims").scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        page.screenshot(path=str(SHOTS / "4-memo.png"))
        cue(7)
        page.locator(".evidence-block").scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        page.screenshot(path=str(SHOTS / "5-evidence.png"))
        page.screenshot(path=str(SHOTS / "2-run.png"), full_page=True)
        cue(8)
        plan = json.loads(PLAN.read_text())
        if plan.get("thin_run"):
            page.goto(f"{BASE}/report/{plan['thin_run']}", wait_until="networkidle", timeout=120000)
            page.wait_for_selector("#memo", timeout=60000)
            page.locator("#verdict").scroll_into_view_if_needed()
            page.wait_for_timeout(600)
            cue(9)
            page.wait_for_timeout(1500)
        else:
            page.wait_for_timeout(1500)
        video = page.video.path()
        context.close()
        browser.close()
    (RAW / "raw.json").write_text(json.dumps({"video": str(video)}))
    print("raw:", video, flush=True)
    build(Path(video), durations, segs)


if __name__ == "__main__":
    main()
