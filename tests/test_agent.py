"""The planner: what runs depends on what the previous tools found."""
from __future__ import annotations

from sextant.agent import Planner, Run
from sextant.solana import is_base58_address
from sextant.tools import Evidence, Sources


class StubGecko:
    def __init__(self):
        self.http = None


def planner() -> Planner:
    return Planner(Sources(StubGecko(), None))  # the planner never calls the sources itself


def facts_run(**facts) -> Run:
    run = Run(mint="Mint111")
    run.facts.update(facts)
    return run


def test_first_step_is_the_token_itself():
    name, args, reason = planner().next_tool(Run(mint="Mint111"))
    assert name == "token_info" and args["mint"] == "Mint111" and reason


def test_order_follows_the_facts():
    p = planner()
    run = facts_run(token_info={"symbol": "T", "top10_pct": 10.0},
                    pools={"liquidity_usd": 800_000.0, "pools": [{"address": "P1"}]})
    p.done.update({"token_info"})
    assert p.next_tool(run)[0] == "pools"
    p.done.add("pools")
    assert p.next_tool(run)[0] == "pool_flow"


def test_high_concentration_sends_it_to_supply_holders():
    p = planner()
    p.done.update({"token_info", "pools", "pool_flow"})
    run = facts_run(token_info={"symbol": "T", "top10_pct": 55.0},
                    pools={"liquidity_usd": 40_000.0, "pools": []},
                    pool_flow={"top_trader_share": 0.1, "trades": 5})
    name, args, reason = p.next_tool(run)
    assert name == "top_holders" and "concentration" in reason or "Liquidity" in reason


def test_dominant_wallet_is_profiled():
    p = planner()
    p.done.update({"token_info", "pools", "pool_flow", "top_holders"})
    run = facts_run(token_info={"symbol": "T", "top10_pct": 20.0},
                    pools={"liquidity_usd": 300_000.0, "pools": []},
                    pool_flow={"top_trader_share": 0.44, "top_trader": "WalletZ", "trades": 20},
                    holders={"rows": [{}], "top_share": 3.0, "top_address": ""})
    name, args, reason = p.next_tool(run)
    assert name == "wallet_profile" and args["address"] == "WalletZ"
    assert "44%" in reason


def test_chain_is_always_asked():
    p = planner()
    p.done.update({"token_info", "pools", "pool_flow", "top_holders", "wallet_profile"})
    run = facts_run(token_info={"symbol": "T", "top10_pct": 9.0},
                    pools={"liquidity_usd": 900_000.0, "pools": []},
                    pool_flow={"top_trader_share": 0.05, "trades": 30},
                    holders={"rows": [], "top_share": None})
    name, args, reason = p.next_tool(run)
    assert name == "mint_on_chain" and "chain itself" in reason


def test_it_stops_when_nothing_is_left():
    p = planner()
    p.done.update({"token_info", "pools", "pool_flow", "top_holders", "wallet_profile", "mint_on_chain",
                   "news", "slot"})
    assert p.next_tool(facts_run()) is None


def test_address_check_matches_base58_rules():
    assert is_base58_address("JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN")
    assert not is_base58_address("0OIl")
    assert not is_base58_address("JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCNx")
    assert not is_base58_address("")
