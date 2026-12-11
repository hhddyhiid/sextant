"""Sextant — the web face of the agent.

    python3 app.py              # http://127.0.0.1:8814

Routes:
    /                       the input page, the demo tokens, what the agent does
    /stream?mint=...        server-sent events: one per tool call, then the memo
    /report/<id>            a saved run, identical to what the stream produced
    /api/investigate/<mint> the whole run as JSON
    /healthz
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from flask import Flask, Response, abort, jsonify, render_template, request, stream_with_context

from sextant import BUILD_ID, __version__, config, memo as memomod, verify
from sextant.agent import investigate_stream
from sextant.coingecko import Cache, CoinGecko
from sextant.http import JsonClient, UpstreamError
from sextant.solana import SolanaRpc, is_base58_address
from sextant.tools import Evidence, Sources, money

app = Flask(__name__, static_folder="static", template_folder="templates")
app.json.sort_keys = False


def connect() -> sqlite3.Connection:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(config.DB_PATH)
    connection.execute("""CREATE TABLE IF NOT EXISTS runs (
        id TEXT PRIMARY KEY, mint TEXT, created_at REAL, memo TEXT, run TEXT)""")
    return connection


def sources() -> Sources:
    http = JsonClient(timeout=config.HTTP_TIMEOUT)
    return Sources(CoinGecko(http, Cache(config.CACHE_TTL)), SolanaRpc(http))


def save(run: dict, memo: dict) -> str:
    run_id = f"{int(time.time())}-{run['mint'][:6]}"
    with connect() as connection:
        connection.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?)",
                           (run_id, run["mint"], time.time(), json.dumps(memo), json.dumps(run)))
    return run_id


def load(run_id: str) -> tuple[dict, dict] | None:
    with connect() as connection:
        row = connection.execute("SELECT memo, run FROM runs WHERE id = ?", (run_id,)).fetchone()
    return (json.loads(row[0]), json.loads(row[1])) if row else None


@app.template_filter("money")
def _money(value):
    return money(value)


@app.get("/healthz")
def healthz():
    return jsonify({"ok": True, "version": __version__, "build": BUILD_ID,
                    "llm": verify.available()})


@app.get("/")
def index():
    demo = []
    for mint in config.DEMO_MINTS:
        demo.append({"mint": mint, "short": f"{mint[:6]}…{mint[-4:]}"})
    return render_template("index.html", demos=demo, build=BUILD_ID, llm=verify.available(),
                           version=__version__)


@app.get("/stream")
def stream():
    mint = (request.args.get("mint") or "").strip()
    if not is_base58_address(mint):
        return jsonify({"error": "that is not a Solana token address (base58, 32 bytes)"}), 400
    explorer = "https://solscan.io/token/" + mint

    @stream_with_context
    def generator():
        src = sources()
        for event in investigate_stream(src, mint):
            if event["type"] == "memo":
                memo = event["memo"]
                evidence = [Evidence(**item) for item in event["run"]["evidence"]]
                memo["narration"] = verify.narrate(evidence, memo, src.gecko.http)
                run_id = save(event["run"], memo)
                event["memo"]["run_id"] = run_id
                event["memo"]["explorer"] = explorer
            yield f"data: {json.dumps(event)}\n\n"
        yield "data: {\"type\": \"done\"}\n\n"

    return Response(generator(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/render/memo")
def render_memo():
    payload = request.get_json(force=True, silent=True) or {}
    memo_payload = payload.get("memo") or payload
    if not memo_payload.get("verdict"):
        return "the run produced no memo", 400
    run = payload.get("run") or {"mint": memo_payload.get("meta", {}).get("mint", ""), "steps": [], "evidence": []}
    return render_template("_memo.html", memo=memo_payload, run=run)


@app.get("/report/<run_id>")
def report(run_id: str):
    row = load(run_id)
    if not row:
        abort(404)
    memo, run = row
    return render_template("report.html", memo=memo, run=run, build=BUILD_ID, standalone=True)


@app.get("/api/investigate/<mint>")
def api_investigate(mint: str):
    if not is_base58_address(mint):
        return jsonify({"error": "not a Solana token address"}), 400
    src = sources()
    memo, run = None, None
    for event in investigate_stream(src, mint):
        if event["type"] == "memo":
            memo, run = event["memo"], event["run"]
    if not memo:
        return jsonify({"error": "the run produced no memo"}), 502
    run_id = save(run, memo)
    return jsonify({"run_id": run_id, "memo": memo, "run": run})


@app.errorhandler(UpstreamError)
def upstream(error: UpstreamError):
    return jsonify({"error": str(error), "source": getattr(error, "source", "")}), 502


if __name__ == "__main__":
    app.run(host=config.HOST, port=config.PORT, threaded=True, debug=False)
