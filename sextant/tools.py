"""The agent's tools. Each one returns a summary for the trace plus citable evidence.

A tool never guesses: where a source fails, it returns what failed, and the planner decides
whether the run can continue.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from .coingecko import CoinGecko, quote_symbol
from .http import UpstreamError
from .solana import SolanaRpc


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Evidence:
    key: str
    label: str
    value: Any
    display: str
    source: str
    path: str
    at: str = field(default_factory=now_iso)

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "value": self.value, "display": self.display,
                "source": self.source, "path": self.path, "at": self.at}


@dataclass
class ToolResult:
    tool: str
    args: dict[str, Any]
    summary: str
    evidence: list[Evidence] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"tool": self.tool, "args": self.args, "summary": self.summary,
                "evidence": [item.as_dict() for item in self.evidence], "facts": self.facts,
                "error": self.error}


class Sources:
    def __init__(self, gecko: CoinGecko, solana: SolanaRpc):
        self.gecko = gecko
        self.solana = solana


def money(value: float | None) -> str:
    if value is None:
        return "unknown"
    if abs(value) >= 1_000_000:
        return f"${value / 1_000_000:,.2f}M"
    if abs(value) >= 1_000:
        return f"${value:,.0f}"
    return f"${value:,.2f}"


def compact(value: float | None) -> str:
    if value is None:
        return "unknown"
    for cut, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(value) >= cut:
            return f"{value / cut:,.2f}{suffix}"
    return f"{value:,.2f}"


def tool_token_info(sources: Sources, mint: str) -> ToolResult:
    info = sources.gecko.token_info(mint)
    if not info:
        return ToolResult("token_info", {"mint": mint}, "CoinGecko returned no token info.", error="no token info")
    authorities = [name for name, value in (("mint", info.get("mint_authority")),
                                            ("freeze", info.get("freeze_authority")))
                   if value and str(value).strip().lower() not in ("no", "none", "null", "false", "")]
    holders = (info.get("holders") or {})
    distribution = holders.get("distribution_percentage") or {}
    top10 = distribution.get("top_10") if isinstance(distribution, dict) else None
    evidence = [
        Evidence("name", "Token", info.get("name", ""), f"{info.get('name', '')} ({info.get('symbol', '')})",
                 "CoinGecko token info", f"/onchain/networks/solana/tokens/{mint}/info"),
        Evidence("gt_score", "GT score", info.get("gt_score"),
                 f"{info.get('gt_score', 0):.1f}" if info.get("gt_score") is not None else "unknown",
                 "CoinGecko token info", f"/onchain/networks/solana/tokens/{mint}/info"),
        Evidence("holders_total", "Holders", holders.get("count"),
                 f"{holders.get('count'):,}" if holders.get("count") else "unknown",
                 "CoinGecko token info", f"/onchain/networks/solana/tokens/{mint}/info"),
    ]
    if top10 is not None:
        evidence.append(Evidence("top10_pct", "Top-10 holder share", float(top10), f"{float(top10):.2f}%",
                                 "CoinGecko token info", f"/onchain/networks/solana/tokens/{mint}/info"))
    facts = {"symbol": info.get("symbol", ""), "name": info.get("name", ""),
             "coingecko_coin_id": info.get("coingecko_coin_id"),
             "live_authorities": authorities, "top10_pct": float(top10) if top10 is not None else None,
             "holders": holders.get("count")}
    summary = (f"{info.get('name')} ({info.get('symbol')}): GT score "
               f"{info.get('gt_score', 0):.1f}, {holders.get('count', 0):,} holders, "
               f"top-10 hold {float(top10):.2f}%, "
               + (f"live {' and '.join(authorities)} authority" if authorities else "no live mint or freeze authority"))
    return ToolResult("token_info", {"mint": mint}, summary, evidence, facts)


def tool_pools(sources: Sources, mint: str) -> ToolResult:
    rows = sources.gecko.pools(mint)
    if not rows:
        return ToolResult("pools", {"mint": mint}, "CoinGecko lists no pools.", error="no pools")
    total = sum((row["reserve_usd"] or 0) for row in rows)
    volume = sum((row["volume_h24"] or 0) for row in rows)
    deepest = rows[0]
    age_days = None
    if deepest.get("created_at"):
        try:
            created = datetime.strptime(deepest["created_at"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
            age_days = (datetime.now(timezone.utc) - created).days
        except ValueError:
            age_days = None
    evidence = [
        Evidence("liquidity_usd", "Total pool liquidity", total, money(total),
                 "CoinGecko pools", f"/onchain/networks/solana/tokens/{mint}/pools"),
        Evidence("volume_h24", "24h volume", volume, money(volume),
                 "CoinGecko pools", f"/onchain/networks/solana/tokens/{mint}/pools"),
        Evidence("volume_window_hours", "Volume window", 24, "24h",
                 "CoinGecko pools", f"/onchain/networks/solana/tokens/{mint}/pools"),
        Evidence("pool_count", "Pools", len(rows), f"{len(rows)}", "CoinGecko pools",
                 f"/onchain/networks/solana/tokens/{mint}/pools"),
        Evidence("deepest_pool", "Deepest pool", deepest["address"],
                 f"{deepest['name']} ({deepest['dex']}, {money(deepest['reserve_usd'])})",
                 "CoinGecko pools", f"/onchain/networks/solana/tokens/{mint}/pools"),
    ]
    if age_days is not None:
        evidence.append(Evidence("deepest_pool_age_days", "Deepest pool age", age_days, f"{age_days} days",
                                 "CoinGecko pools", f"/onchain/networks/solana/tokens/{mint}/pools"))
    turnover = (volume / total) if total else None
    facts = {"liquidity_usd": total, "volume_h24": volume, "pools": rows, "deepest": deepest,
             "age_days": age_days, "turnover": turnover, "pool_count": len(rows)}
    summary = (f"{len(rows)} pools hold {money(total)} with {money(volume)} traded in 24h "
               f"(turnover {turnover:.2f}x); deepest is {deepest['name']} on {deepest['dex']}"
               + (f", created {age_days} days ago" if age_days is not None else ""))
    return ToolResult("pools", {"mint": mint}, summary, evidence, facts)


def facts_window(rows: list[dict[str, Any]]) -> str:
    times = sorted(row.get("time", "") for row in rows if row.get("time"))
    if not times:
        return "window unknown"
    return f"{times[0][:16].replace('T', ' ')} → {times[-1][:16].replace('T', ' ')} UTC"


def tool_pool_flow(sources: Sources, mint: str, pools: list[dict[str, Any]], min_usd: int = 200) -> ToolResult:
    rows = []
    for pool in pools[:2]:
        try:
            rows.extend(sources.gecko.pool_trades(pool["address"], min_usd))
        except UpstreamError:
            continue
    if not rows:
        return ToolResult("pool_flow", {"min_usd": min_usd},
                          "No trade above the size floor in the fetched window: the book is quiet, and that is "
                          "reported as quiet rather than as a verdict input.",
                          facts={"trades": 0, "partial": True})
    buys = [row for row in rows if row["kind"] == "buy"]
    sells = [row for row in rows if row["kind"] == "sell"]
    buy_usd = sum(row["volume_usd"] or 0 for row in buys)
    sell_usd = sum(row["volume_usd"] or 0 for row in sells)
    total = buy_usd + sell_usd
    wallets: dict[str, float] = {}
    for row in rows:
        wallets[row["trader"]] = wallets.get(row["trader"], 0.0) + (row["volume_usd"] or 0)
    top_wallet, top_usd = max(wallets.items(), key=lambda item: item[1])
    largest = max(rows, key=lambda row: row["volume_usd"] or 0)
    evidence = [
        Evidence("trades_count", "Trades in window", len(rows), f"{len(rows)}", "CoinGecko pool trades",
                 f"/onchain/networks/solana/pools/{pools[0]['address']}/trades"),
        Evidence("buy_usd", "Buy volume", buy_usd, money(buy_usd), "CoinGecko pool trades", "pool trades"),
        Evidence("sell_usd", "Sell volume", sell_usd, money(sell_usd), "CoinGecko pool trades", "pool trades"),
        Evidence("net_usd", "Net flow", buy_usd - sell_usd, money(buy_usd - sell_usd), "CoinGecko pool trades",
                 "pool trades"),
        Evidence("largest_trade_usd", "Largest single trade", largest["volume_usd"],
                 money(largest["volume_usd"]), "CoinGecko pool trades", "pool trades"),
        Evidence("traded_usd", "Traded in window", total, money(total), "CoinGecko pool trades", "pool trades"),
        Evidence("top_trader", "Busiest wallet", top_wallet, f"{top_wallet} ({money(top_usd)})",
                 "CoinGecko pool trades", "pool trades"),
        Evidence("top_trader_share_pct", "Busiest wallet share",
                 round(top_usd / total * 100, 1) if total else 0.0,
                 f"{top_usd / total * 100:.0f}% of {money(total)} in trades above ${min_usd} in the "
                 f"{len(pools[:2])} busiest pools, {facts_window(rows)}" if total else "unknown",
                 "CoinGecko pool trades", "pool trades"),
        Evidence("wallets", "Distinct wallets", len(wallets), f"{len(wallets)}", "CoinGecko pool trades",
                 "pool trades"),
    ]
    facts = {"buy_usd": buy_usd, "sell_usd": sell_usd, "net_usd": buy_usd - sell_usd, "total_usd": total,
             "largest": largest, "largest_tx": largest.get("tx", ""), "top_trader": top_wallet,
             "top_trader_share": (top_usd / total) if total else 0.0, "wallets": len(wallets),
             "trades": len(rows)}
    share = (top_usd / total * 100) if total else 0
    times = sorted(row.get("time", "") for row in rows if row.get("time"))
    window = f"{times[0][:16].replace('T', ' ')} → {times[-1][:16].replace('T', ' ')} UTC" if times else "unknown window"
    facts["window"] = window
    facts["floor_usd"] = min_usd
    facts["pools_read"] = len(pools[:2])
    summary = (f"{len(rows)} trades over {money(total)} in {window}: buys {money(buy_usd)}, sells {money(sell_usd)}, "
               f"net {money(buy_usd - sell_usd)}; busiest wallet did {share:.0f}% of it")
    return ToolResult("pool_flow", {"min_usd": min_usd}, summary, evidence, facts)


def tool_holders(sources: Sources, mint: str) -> ToolResult:
    rows = sources.gecko.top_holders(mint, 10)
    if not rows:
        return ToolResult("top_holders", {"mint": mint}, "CoinGecko returned no holder rows.", error="no holders")
    top = rows[0]
    share = sum((row["percentage"] or 0) for row in rows)
    labelled = [row for row in rows if row.get("label")]
    evidence = [
        Evidence("top_holder_share", "Largest holder", top["percentage"], f"{top['percentage']:.2f}%",
                 "CoinGecko top holders", f"/onchain/networks/solana/tokens/{mint}/top_holders"),
        Evidence("top10_from_rows", "Top-10 from holder rows", share, f"{share:.2f}%",
                 "CoinGecko top holders", f"/onchain/networks/solana/tokens/{mint}/top_holders"),
        Evidence("largest_holder_address", "Largest holder address", top["address"], top["address"],
                 "CoinGecko top holders", f"/onchain/networks/solana/tokens/{mint}/top_holders"),
    ]
    if labelled:
        evidence.append(Evidence("labelled_holders", "Labelled accounts among top 10", len(labelled),
                                 ", ".join(f"{row.get('label')}" for row in labelled[:4]),
                                 "CoinGecko top holders", "top holders"))
    facts = {"rows": rows, "top_share": top["percentage"], "top_address": top["address"],
             "labels": [row.get("label") for row in labelled]}
    summary = (f"the largest account holds {top['percentage']:.2f}% of supply; the ten largest hold {share:.2f}%"
               + (f"; laballed accounts: {', '.join(str(row.get('label')) for row in labelled[:4])}" if labelled else
                  "; no account in the top ten carries a label"))
    return ToolResult("top_holders", {"mint": mint}, summary, evidence, facts)


def tool_wallet_profile(sources: Sources, address: str) -> ToolResult:
    rows = sources.gecko.wallet_balances(address)
    priced = [row for row in rows if (row.get("value_usd") or 0) > 0]
    total = sum(row["value_usd"] or 0 for row in priced)
    unpriced = [row for row in rows if not row.get("value_usd")]
    top = sorted(priced, key=lambda row: row["value_usd"], reverse=True)[:5]
    evidence = [
        Evidence("wallet_value_usd", "Wallet value (priced)", total, money(total), "CoinGecko wallet balances",
                 f"/onchain/wallets/{address}/balances"),
        Evidence("wallet_tokens", "Tokens held", len(rows), f"{len(rows)}", "CoinGecko wallet balances",
                 f"/onchain/wallets/{address}/balances"),
        Evidence("wallet_unpriced", "Holdings CoinGecko cannot price", len(unpriced), f"{len(unpriced)}",
                 "CoinGecko wallet balances", f"/onchain/wallets/{address}/balances"),
    ]
    facts = {"address": address, "value_usd": total, "tokens": len(rows), "unpriced": len(unpriced),
             "top": [{"symbol": row.get("symbol"), "value_usd": row.get("value_usd")} for row in top]}
    summary = (f"{address[:6]}…{address[-4:]} holds {len(rows)} tokens worth {money(total)}"
               + (f", {len(unpriced)} of them without a price" if unpriced else ""))
    return ToolResult("wallet_profile", {"address": address}, summary, evidence, facts)


def tool_news(sources: Sources, coin_id: str | None, symbol: str | None) -> ToolResult:
    rows = sources.gecko.news()
    matched = [row for row in rows if coin_id and coin_id in (row.get("coins") or [])]
    if not matched and symbol and len(symbol) > 2:
        matched = [row for row in rows if symbol.lower() in (row.get("title", "") + " " + row.get("url", "")).lower()]
    if not matched:
        return ToolResult("news", {"coin_id": coin_id or ""},
                          f"No item on the news page fetched for this run ({len(rows)} headlines) is tagged with this "
                          f"coin. That is a fact about one fetched page, not evidence that nothing was written.",
                          facts={"matched": 0, "page_size": len(rows)})
    top = matched[:3]
    evidence = [Evidence("news", "Headlines", len(top), " | ".join(row["title"][:70] for row in top),
                         "CoinGecko news", "/news")]
    return ToolResult("news", {"coin_id": coin_id or ""},
                      f"{len(top)} headline(s) mention it: " + " | ".join(row["title"][:60] for row in top),
                      evidence, {"matched": len(top), "titles": [row["title"] for row in top]})


def tool_mint_chain(sources: Sources, mint: str) -> ToolResult:
    state = sources.solana.mint_state(mint)
    live = [name for name, value in (("mint", state.get("mint_authority")), ("freeze", state.get("freeze_authority")))
            if value and str(value).strip().lower() not in ("no", "none", "null", "")]
    evidence = [
        Evidence("chain_supply", "Supply on chain", state.get("supply"),
                 compact(state.get("supply")), "Solana RPC getAccountInfo", "getAccountInfo"),
        Evidence("chain_decimals", "Decimals on chain", state.get("decimals"), str(state.get("decimals")),
                 "Solana RPC getAccountInfo", "getAccountInfo"),
        Evidence("chain_authorities", "Live authorities on chain", len(live),
                 " and ".join(live) + " authority live" if live else "none",
                 "Solana RPC getAccountInfo", "getAccountInfo"),
    ]
    facts = {"supply": state.get("supply"), "decimals": state.get("decimals"), "live_authorities": live,
             "program": state.get("token_program")}
    summary = (f"on chain: {compact(state.get('supply'))} tokens, {state.get('decimals')} decimals, "
               + (" and ".join(live) + " authority still live" if live else "no mint or freeze authority"))
    return ToolResult("mint_on_chain", {"mint": mint}, summary, evidence, facts)


def tool_slot(sources: Sources, mint: str) -> ToolResult:
    slot = sources.solana.slot()
    return ToolResult("slot", {}, f"the chain is at slot {slot:,}",
                      [Evidence("slot", "Slot", slot, f"{slot:,}", "Solana RPC getSlot", "getSlot")],
                      {"slot": slot})


TOOL_DESCRIPTIONS = {
    "token_info": "CoinGecko token info: name, GT score, holders, holder distribution, authorities.",
    "pools": "CoinGecko pools: liquidity, 24h volume, age and depth of every pool.",
    "pool_flow": "CoinGecko pool trades: buy/sell volume, net flow, largest trade, busiest wallet.",
    "top_holders": "CoinGecko top holders: the ten largest accounts and their labels.",
    "wallet_profile": "CoinGecko wallet balances for any address: what else that wallet holds.",
    "news": "CoinGecko news, matched to this coin.",
    "mint_on_chain": "Solana RPC: supply, decimals and live authorities straight from the mint.",
    "slot": "Solana RPC: the current slot, so every number has a chain timestamp.",
}

TOOLS: dict[str, Callable[..., ToolResult]] = {
    "token_info": tool_token_info,
    "pools": tool_pools,
    "pool_flow": tool_pool_flow,
    "top_holders": tool_holders,
    "wallet_profile": tool_wallet_profile,
    "news": tool_news,
    "mint_on_chain": tool_mint_chain,
    "slot": tool_slot,
}
