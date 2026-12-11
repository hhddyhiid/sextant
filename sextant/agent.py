"""The agent loop: a planner that picks the next tool from what the last ones found.

This is the part that makes it an agent rather than a dashboard: the tools that run depend on
the answers. A thin token gets its holder table and the wallet behind its volume read; a deep,
clean token does not. Every decision is printed in the trace, so a reader can see why the agent
went where it went — and what it chose not to do.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Iterator

from . import memo as memomod
from .coingecko import CoinGecko
from .http import UpstreamError
from .solana import SolanaRpc
from .tools import Evidence, Sources, ToolResult, TOOL_DESCRIPTIONS


@dataclass
class Run:
    mint: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.time)

    def as_dict(self) -> dict[str, Any]:
        return {"mint": self.mint, "steps": self.steps,
                "evidence": [item.as_dict() for item in self.evidence],
                "facts": self.facts,
                "errors": self.errors, "seconds": round(time.time() - self.started, 1)}


class Planner:
    """Chooses tools. Small on purpose: every rule is a sentence a reader can check."""

    def __init__(self, sources: Sources):
        self.sources = sources
        self.done: set[str] = set()
        self.slot: int | None = None

    def next_tool(self, run: Run) -> tuple[str, dict[str, Any], str] | None:
        facts = run.facts
        if "token_info" not in self.done:
            return "token_info", {"mint": run.mint}, "Start with the token's own record."
        if "pools" not in self.done:
            return "pools", {"mint": run.mint}, "A token's risk lives in its pools, so read them next."
        pools = facts.get("pools", {})
        liquidity = pools.get("liquidity_usd") or 0
        if "pool_flow" not in self.done:
            return "pool_flow", {"mint": run.mint, "pools": pools.get("pools", [])[:2]}, \
                "Read the actual trades: buys, sells and who is behind them."
        if "top_holders" not in self.done and (liquidity < 150_000 or (facts.get("token_info", {}).get("top10_pct") or 0) >= 25):
            return "top_holders", {"mint": run.mint}, \
                f"Liquidity is ${liquidity:,.0f} and concentration looked high, so check who holds it."
        flow = facts.get("pool_flow", {})
        wallets_done = len([s for s in run.steps if s["tool"] == "wallet_profile"])
        if wallets_done == 0 and (flow.get("top_trader_share") or 0) >= 0.3 and flow.get("top_trader"):
            return "wallet_profile", {"address": flow["top_trader"]}, \
                f"One wallet did {(flow.get('top_trader_share') or 0) * 100:.0f}% of the volume — look at what else it holds."
        holders = facts.get("holders", {})
        if wallets_done == 0 and (holders.get("top_share") or 0) >= 8 and holders.get("top_address"):
            return "wallet_profile", {"address": holders["top_address"]}, \
                f"The largest holder owns {holders['top_share']:.1f}% of supply — is it a market maker or a wallet?"
        if "mint_on_chain" not in self.done:
            return "mint_on_chain", {"mint": run.mint}, \
                "Ask the chain itself: supply, decimals and whether the authorities are really revoked."
        if "news" not in self.done and facts.get("token_info", {}).get("coingecko_coin_id"):
            return "news", {"coin_id": facts["token_info"]["coingecko_coin_id"],
                            "symbol": facts["token_info"].get("symbol")}, \
                "Check whether anything was written about it in the same window."
        if "slot" not in self.done:
            return "slot", {}, "Stamp the run with the chain's own clock."
        return None


def execute_tool(name: str, args: dict[str, Any], sources: Sources) -> ToolResult:
    from . import tools

    if name == "pool_flow":
        return tools.tool_pool_flow(sources, args["mint"], args.get("pools", []))
    if name == "wallet_profile":
        return tools.tool_wallet_profile(sources, args["address"])
    if name == "news":
        return tools.tool_news(sources, args.get("coin_id"), args.get("symbol"))
    if name == "mint_on_chain":
        return tools.tool_mint_chain(sources, args["mint"])
    if name == "slot":
        return tools.tool_slot(sources, args.get("mint", ""))
    if name == "top_holders":
        return tools.tool_holders(sources, args["mint"])
    if name == "pools":
        return tools.tool_pools(sources, args["mint"])
    if name == "token_info":
        return tools.tool_token_info(sources, args["mint"])
    raise ValueError(f"unknown tool {name}")


def investigate_stream(sources: Sources, mint: str, max_steps: int = 9) -> Iterator[dict[str, Any]]:
    """Yield one event per step, then the memo. The web app forwards these to the browser."""
    planner = Planner(sources)
    run = Run(mint=mint)
    yield {"type": "start", "mint": mint, "tools_available": TOOL_DESCRIPTIONS}

    stopped = "step limit reached"
    for _ in range(max_steps):
        choice = planner.next_tool(run)
        if not choice:
            stopped = "applicable checks completed"
            break
        name, args, reason = choice
        planner.done.add(name)
        started = time.time()
        yield {"type": "thinking", "reason": reason, "tool": name}
        try:
            result = execute_tool(name, args, sources)
        except UpstreamError as exc:
            result = ToolResult(name, args, f"{name} failed: {exc}", error=str(exc))
        except Exception as exc:  # a tool must not take the run down
            result = ToolResult(name, args, f"{name} crashed: {exc}", error=str(exc))
        duration = round((time.time() - started) * 1000)
        status = "error" if result.error else ("partial" if result.facts.get("partial") else "ok")
        step = {"tool": name, "args": args, "reason": reason, "summary": result.summary,
                "ms": duration, "error": result.error, "status": status,
                "evidence": [item.as_dict() for item in result.evidence]}
        run.steps.append(step)
        if result.error:
            run.errors.append(result.error)
            yield {"type": "step", **step}
            continue
        run.evidence.extend(result.evidence)
        key = {"token_info": "token_info", "pools": "pools", "pool_flow": "pool_flow",
               "top_holders": "holders", "mint_on_chain": "mint_on_chain", "news": "news",
               "slot": "slot"}.get(name)
        if name == "wallet_profile":
            run.facts.setdefault("wallets", []).append(
                {"address": args.get("address"), "value_usd": result.facts.get("value_usd"),
                 "tokens": result.facts.get("tokens"), "unpriced": result.facts.get("unpriced")})
        elif key:
            run.facts[key] = result.facts
        yield {"type": "step", **step}

    memo = memomod.build(run.evidence, run.facts)
    if run.errors:
        stopped = "evidence incomplete: " + "; ".join(run.errors[:2])
    if not memo.get("coverage", {}).get("complete", True):
        stopped = "evidence incomplete: " + ", ".join(memo["coverage"].get("missing", []))
    memo["meta"] = {"mint": mint, "seconds": round(time.time() - run.started, 1),
                    "steps": len(run.steps), "errors": run.errors,
                    "tools_used": [step["tool"] for step in run.steps],
                    "stop_reason": stopped,
                    "slot": run.facts.get("slot", {}).get("slot")}
    yield {"type": "memo", "memo": memo, "run": run.as_dict()}
