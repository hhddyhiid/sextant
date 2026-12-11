"""The memo must only state numbers the tools measured."""
from __future__ import annotations

from sextant import memo
from sextant.tools import Evidence


def ev(key: str, value, display: str) -> Evidence:
    return Evidence(key, key, value, display, "test", "test")


def test_numbers_in_reads_commas_and_decimals():
    assert memo.numbers_in("$1,234.50 and 12 and -3") == [1234.5, 12.0, -3.0]


def test_measured_numbers_pass():
    evidence = [ev("liquidity_usd", 48000.0, "$48,000"), ev("top10_pct", 61.4, "61.40%")]
    assert memo.unsupported_numbers("Liquidity is $48,000 and the top ten hold 61.4%.", evidence) == []


def test_invented_number_is_caught():
    evidence = [ev("liquidity_usd", 48000.0, "$48,000")]
    assert memo.unsupported_numbers("Liquidity is $61,000.", evidence) == [61000.0]


def test_near_miss_rounding_is_caught():
    evidence = [ev("top_trader_share_pct", 49.3, "49%")]
    assert memo.unsupported_numbers("one wallet did 52% of volume", evidence) == [52.0]


def test_words_without_numbers_are_fine():
    evidence = [ev("chain_authorities", 0, "none")]
    assert memo.unsupported_numbers("No mint authority is live on the mint.", evidence) == []


def _facts(**over):
    facts = {
        "token_info": {"symbol": "TST", "name": "Test", "live_authorities": [], "top10_pct": 12.0,
                       "holders": 5000, "coingecko_coin_id": None},
        "pools": {"liquidity_usd": 400_000.0, "volume_h24": 90_000.0, "pool_count": 4, "age_days": 200,
                  "turnover": 0.225, "pools": []},
        "pool_flow": {"buy_usd": 60_000.0, "sell_usd": 30_000.0, "net_usd": 30_000.0, "total_usd": 90_000.0,
                      "top_trader": "", "top_trader_share": 0.1, "trades": 40, "largest": {}},
        "holders": {"rows": [], "top_share": None, "top_address": ""},
        "mint_on_chain": {"live_authorities": [], "decimals": 6, "supply": 1e9},
        "wallets": [],
    }
    for key, value in over.items():
        facts[key] = value if value is None else {**facts.get(key, {}), **value}
    return facts


def test_clean_token_is_investigable():
    evidence = [ev("liquidity_usd", 400000.0, "$400,000"), ev("volume_h24", 90000.0, "$90,000"),
                ev("volume_window_hours", 24, "24h"),
                ev("top10_pct", 12.0, "12.00%"), ev("chain_authorities", 0, "none"),
                ev("trades_count", 40, "40"), ev("buy_usd", 60000.0, "$60,000"),
                ev("sell_usd", 30000.0, "$30,000"), ev("deepest_pool_age_days", 200, "200 days"),
                ev("pool_count", 4, "4")]
    result = memo.build(evidence, _facts())
    assert result["verdict"]["label"] == "investigable"
    assert result["red_flags"] == []
    for claim in result["claims"]:
        assert claim["unsupported"] == [], claim


def test_live_authority_and_thin_liquidity_are_flags():
    facts = _facts(token_info={"live_authorities": ["mint", "freeze"]},
                   pools={"liquidity_usd": 9_000.0, "turnover": 5.0})
    evidence = [ev("liquidity_usd", 9000.0, "$9,000"), ev("volume_h24", 45000.0, "$45,000"),
                ev("volume_window_hours", 24, "24h"),
                ev("chain_authorities", 2, "mint and freeze authority live")]
    result = memo.build(evidence, facts)
    assert result["verdict"]["label"] == "avoid"
    assert any("mint authority is still live" in flag for flag in result["red_flags"])
    assert any("freeze authority is still live" in flag for flag in result["red_flags"])


def test_one_wallet_behind_volume_is_flagged():
    facts = _facts(pool_flow={"top_trader_share": 0.62, "top_trader": "WalletA"})
    evidence = [ev("trades_count", 10, "10"), ev("buy_usd", 1.0, "$1"), ev("sell_usd", 1.0, "$1"),
                ev("top_trader_share_pct", 62.0, "62%")]
    result = memo.build(evidence, facts)
    assert any("did 62% of the fetched volume" in flag for flag in result["red_flags"])


def test_unknowns_are_stated_when_sources_are_missing():
    facts = _facts(holders={"rows": [], "top_share": None}, mint_on_chain=None)
    result = memo.build([], facts)
    text = " ".join(result["unknowns"])
    assert "mint account could not be read" in text
    assert "holder table" in text


def test_missing_chain_read_withholds_the_verdict():
    """An outage is not a finding: if the mint could not be read, no verdict is given."""
    facts = _facts(mint_on_chain=None)
    facts["mint_on_chain"] = {}
    evidence = [ev("liquidity_usd", 400000.0, "$400,000"), ev("top10_pct", 12.0, "12.00%")]
    result = memo.build(evidence, facts)
    assert result["verdict"]["label"] == "not concluded"
    assert result["verdict"]["score"] is None
    assert result["coverage"]["complete"] is False
    assert "Mint account on chain" in result["coverage"]["missing"]
    assert "No verdict is given" in result["verdict"]["summary"]


def test_unpriced_holdings_are_an_unknown_not_a_flag():
    facts = _facts()
    facts["wallets"] = [{"address": "W1", "unpriced": 30, "tokens": 31, "value_usd": 12.0}]
    result = memo.build([ev("liquidity_usd", 400000.0, "$400,000")], facts)
    assert not any("rug" in flag.lower() or "airdrop" in flag.lower() for flag in result["red_flags"])
    assert any("without a price" in note for note in result["unknowns"])
