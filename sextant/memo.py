"""The memo: what the agent concluded, with every claim tied to the evidence that supports it."""
from __future__ import annotations

import re
from typing import Any

from .tools import Evidence

NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def numbers_in(text: str) -> list[float]:
    found = []
    for match in NUMBER.finditer(text or ""):
        raw = match.group(0).replace(",", "")
        try:
            found.append(float(raw))
        except ValueError:
            continue
    return found


def evidence_numbers(evidence: list[Evidence]) -> set[float]:
    values: set[float] = set()
    for item in evidence:
        if isinstance(item.value, (int, float)):
            values.add(round(float(item.value), 6))
            values.add(round(float(item.value), 2))
        for number in numbers_in(item.display):
            values.add(round(number, 6))
            values.add(round(number, 2))
    return values


def unsupported_numbers(text: str, evidence: list[Evidence]) -> list[float]:
    """Numbers a sentence states that no evidence item contains.

    Rounded forms are accepted (1,234 vs 1234.0 vs $1.2k is not), so the check is strict on
    purpose: a memo that mentions a number must have measured it.
    """
    allowed = evidence_numbers(evidence)
    bad = []
    for number in numbers_in(text):
        rounded = round(number, 2)
        if rounded in allowed:
            continue
        if any(abs(rounded - value) <= max(0.01, abs(value) * 0.001) for value in allowed):
            continue
        bad.append(number)
    return bad


def claim(text: str, evidence: list[Evidence], keys: list[str]) -> dict[str, Any]:
    return {"text": text, "evidence": keys, "unsupported": unsupported_numbers(text, evidence)}


def build(evidence: list[Evidence], facts: dict[str, Any]) -> dict[str, Any]:
    """Turn the gathered facts into a verdict, claims, red flags and unknowns."""
    info = facts.get("token_info", {})
    pools = facts.get("pools", {})
    flow = facts.get("pool_flow", {})
    holders = facts.get("holders", {})
    mint = facts.get("mint_on_chain") or {}
    wallets = facts.get("wallets", [])

    symbol = info.get("symbol") or "this token"
    score = 0
    reasons: list[str] = []
    red_flags: list[str] = []
    unknowns: list[str] = []

    authorities = info.get("live_authorities") or mint.get("live_authorities") or []
    if "mint" in authorities:
        score += 25
        red_flags.append("The mint authority is still live: the supply can be increased at will.")
    if "freeze" in authorities:
        score += 15
        red_flags.append("The freeze authority is still live: holders' transfers can be frozen.")

    top10 = info.get("top10_pct")
    if top10 is None and holders.get("top_share") is not None:
        top10 = holders.get("top_share")
    if top10 is not None:
        if top10 >= 50:
            score += 20
            reasons.append(f"The ten largest accounts hold {top10:.1f}% of supply.")
        elif top10 >= 30:
            score += 10
            reasons.append(f"Top-10 concentration is {top10:.1f}%.")

    liquidity = pools.get("liquidity_usd")
    if liquidity is not None:
        if liquidity < 25_000:
            score += 25
            red_flags.append(f"Liquidity is only ${liquidity:,.0f}: an exit of any size moves the price.")
        elif liquidity < 100_000:
            score += 10
            reasons.append(f"Liquidity is ${liquidity:,.0f}, thin for a position of any size.")

    turnover = pools.get("turnover")
    if turnover is not None and turnover >= 3:
        score += 10
        reasons.append(f"24h volume is {turnover:.1f}x the pool liquidity: the book is being churned.")

    top_share = flow.get("top_trader_share") or 0
    window = flow.get("window") or "the fetched window"
    floor = flow.get("floor_usd")
    flow_scope = (f"trades above ${floor} in {flow.get('pools_read', 0)} pools, {window}"
                  if floor else window)
    if top_share >= 0.5:
        score += 15
        red_flags.append(f"One wallet did {top_share * 100:.0f}% of the fetched volume ({flow_scope}).")
    elif top_share >= 0.35:
        score += 8
        reasons.append(f"The busiest wallet did {top_share * 100:.0f}% of the fetched volume ({flow_scope}).")

    if flow.get("net_usd") is not None and flow.get("net_usd") < 0:
        reasons.append(f"Net flow in the window is ${flow['net_usd']:,.0f} (selling).")

    for wallet in wallets:
        if (wallet.get("unpriced") or 0) >= 20:
            unknowns.append(f"A wallet in this token's flow holds {wallet['unpriced']} tokens CoinGecko returned "
                            f"without a price. The cause is unknown — an airdropped dust position, a dead pool or a "
                            f"listing gap all look the same here — so it is not counted against the token.")

    if mint and info:
        if mint.get("decimals") is not None and info.get("decimals") is not None and mint["decimals"] != info["decimals"]:
            red_flags.append("CoinGecko and the mint disagree on decimals.")
    if not mint:
        unknowns.append("The mint account could not be read from the RPC, so supply and authorities are CoinGecko's word only.")
    if not holders.get("rows"):
        unknowns.append("No holder table was available, so concentration could not be checked twice.")
    if not flow.get("trades"):
        unknowns.append("No trades above the size floor, so recent flow is unknown rather than quiet.")
    unknowns.append("Holder labels are CoinGecko's, not identities; a labelled exchange wallet is not the team.")
    unknowns.append("Nothing here knows the deployer's history or whether the token is a copy of another.")

    checks = [
        ("Token record (CoinGecko)", "ok" if info else "missing",
         "name, symbol, decimals and the holder table" if info else "CoinGecko returned no token record"),
        ("Pools and liquidity", "ok" if pools.get("liquidity_usd") is not None else "missing",
         "every pool's reserve and volume" if pools.get("liquidity_usd") is not None else "no pool data"),
        ("Mint account on chain", "ok" if mint else "missing",
         "supply, decimals and the live authorities" if mint else "the RPC did not return the mint account"),
        ("Holder concentration", "ok" if top10 is not None else "missing",
         "ten largest accounts" if top10 is not None else "no holder table, so concentration was not checked"),
        ("Recent trades", "ok" if flow.get("trades") else "not applicable",
         f"{flow.get('trades', 0)} trades above the size floor" if flow.get("trades")
         else "no trade above the size floor: a quiet book, not a verified one"),
    ]
    missing = [name for name, status, _ in checks if status == "missing"]
    complete = not missing
    coverage = {"checks": [{"name": n, "status": st, "note": note} for n, st, note in checks],
                "complete": complete, "missing": missing}

    score = min(100, score)
    label, level = ("investigable", "ok") if score < 25 else (("caution", "warn") if score < 55 else ("avoid", "bad"))
    if not complete:
        withheld = ("Evidence incomplete: " + ", ".join(missing) +
                    ". No verdict is given on this run — a score built on a missing check would read as a conclusion "
                    "the evidence does not support. The claims below are what was actually measured.")
        return {
            "verdict": {"label": "not concluded", "level": "unknown", "score": None,
                        "headline": f"{symbol}: not concluded", "summary": withheld},
            "coverage": coverage,
            "claims": claims_so_far(evidence, facts),
            "red_flags": red_flags,
            "observations": reasons,
            "unknowns": unknowns,
            "what_would_change": _would_change(authorities, liquidity, top_share, top10),
        }

    claims = []
    if pools.get("liquidity_usd") is not None:
        claims.append(claim(
            f"The market is ${pools['liquidity_usd']:,.0f} of pool liquidity across "
            f"{pools.get('pool_count', 0)} pools, with ${pools.get('volume_h24', 0):,.0f} traded in 24 hours.",
            evidence, ["liquidity_usd", "volume_h24", "pool_count"]))
    if flow.get("trades"):
        claims.append(claim(
            f"In the recent window, {flow['trades']} trades moved ${flow['buy_usd'] + flow['sell_usd']:,.0f}: "
            f"buys ${flow['buy_usd']:,.0f} against sells ${flow['sell_usd']:,.0f}.",
            evidence, ["trades_count", "buy_usd", "sell_usd"]))
    if top10 is not None:
        claims.append(claim(f"The top ten accounts hold {top10:.2f}% of supply.", evidence,
                            ["top10_pct", "top10_from_rows"]))
    if authorities:
        claims.append(claim(f"{' and '.join(authorities)} authorities are still live on the mint, "
                            f"confirmed on chain.", evidence, ["chain_authorities"]))
    else:
        claims.append(claim("No mint or freeze authority is live on the mint, confirmed on chain.", evidence,
                            ["chain_authorities"]))
    if pools.get("age_days") is not None:
        claims.append(claim(f"The deepest pool was created {pools['age_days']} days ago.", evidence,
                            ["deepest_pool_age_days"]))
    if flow.get("top_trader"):
        claims.append(claim(f"The busiest wallet in the window ({flow['top_trader'][:8]}…) did "
                            f"{top_share * 100:.0f}% of the fetched volume: trades above ${flow.get('floor_usd')} in "
                            f"{flow.get('pools_read', 0)} pools, {window}.", evidence, ["top_trader"]))

    return {
        "verdict": {"label": label, "level": level, "score": round(score, 1),
                    "headline": f"{symbol}: {label}", "summary": _summary(label, reasons, red_flags)},
        "coverage": coverage,
        "claims": claims,
        "red_flags": red_flags,
        "observations": reasons,
        "unknowns": unknowns,
        "what_would_change": _would_change(authorities, liquidity, top_share, top10),
    }


def claims_so_far(evidence: list[Evidence], facts: dict[str, Any]) -> list[dict[str, Any]]:
    """Claims for an incomplete run: only what was actually measured."""
    info = facts.get("token_info", {})
    pools = facts.get("pools", {})
    flow = facts.get("pool_flow", {})
    claims = []
    if pools.get("liquidity_usd") is not None:
        claims.append(claim(
            f"The market is ${pools['liquidity_usd']:,.0f} of pool liquidity across "
            f"{pools.get('pool_count', 0)} pools, with ${pools.get('volume_h24', 0):,.0f} traded in 24 hours.",
            evidence, ["liquidity_usd", "volume_h24", "pool_count"]))
    if flow.get("trades"):
        claims.append(claim(
            f"In the recent window, {flow['trades']} trades moved ${flow['buy_usd'] + flow['sell_usd']:,.0f}.",
            evidence, ["trades_count", "buy_usd", "sell_usd"]))
    top10 = info.get("top10_pct")
    if top10 is not None:
        claims.append(claim(f"The top ten accounts hold {top10:.2f}% of supply.", evidence, ["top10_pct"]))
    return claims


def _summary(label: str, reasons: list[str], red_flags: list[str]) -> str:
    if label == "avoid":
        first = red_flags[0] if red_flags else (reasons[0] if reasons else "")
        return "The evidence argues against this one. " + first
    if label == "caution":
        first = (red_flags + reasons)[0] if (red_flags or reasons) else ""
        return "Nothing fatal, and nothing that makes this comfortable. " + first
    return "The evidence is unremarkable for a long-tail token: no live authorities, depth that can absorb a position, " \
           "flow spread across wallets."


def _would_change(authorities: list[str], liquidity: float | None, top_share: float, top10: float | None) -> list[str]:
    changes = []
    if "mint" in authorities:
        changes.append("The mint authority being revoked would remove the largest single risk.")
    if liquidity is not None and liquidity < 100_000:
        changes.append("Liquidity above $100,000 would make an exit of a real size possible.")
    if top_share >= 0.35:
        changes.append("Volume spreading across more wallets would make the flow look like a market.")
    if top10 is not None and top10 >= 30:
        changes.append("A lower top-10 share, or labelled exchange wallets among them, would explain the concentration.")
    changes.append("A verifiable deployer history is outside what this agent can see; it would change the call either way.")
    return changes
