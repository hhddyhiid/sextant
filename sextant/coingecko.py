"""CoinGecko reads, each returning plain dicts the tools can cite."""
from __future__ import annotations

import threading
import time
from typing import Any

from .config import CACHE_TTL, COINGECKO_API_KEY, COINGECKO_BASE, SOL_MINT, USDC_MINT
from .http import JsonClient, UpstreamError


class Cache:
    def __init__(self, ttl: float = CACHE_TTL):
        self.ttl = ttl
        self._data: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: str):
        with self._lock:
            hit = self._data.get(key)
            if not hit:
                return None
            stamp, value = hit
            if time.time() - stamp > self.ttl:
                self._data.pop(key, None)
                return None
            return value

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = (time.time(), value)


def _f(value: Any) -> float | None:
    try:
        return None if value in (None, "") else float(value)
    except (TypeError, ValueError):
        return None


class CoinGecko:
    def __init__(self, http: JsonClient, cache: Cache | None = None, api_key: str = ""):
        self.http = http
        self.cache = cache or Cache()
        self.api_key = api_key or COINGECKO_API_KEY
        self.calls: list[str] = []

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise UpstreamError("no CoinGecko API key configured", source="coingecko")
        return {"x-cg-pro-api-key": self.api_key, "accept": "application/json"}

    def _get(self, path: str, params: dict[str, Any] | None = None, ttl: float | None = None) -> Any:
        key = f"{path}|{sorted((params or {}).items())}"
        ttl = CACHE_TTL if ttl is None else ttl
        if ttl:
            hit = self.cache.get(key)
            if hit is not None:
                return hit
        self.calls.append(path)
        payload = self.http.get_json(f"{COINGECKO_BASE}{path}", params, headers=self._headers(),
                                     source=f"coingecko{path}")
        if ttl:
            self.cache.put(key, payload)
        return payload

    # -- token -------------------------------------------------------------
    def token_info(self, mint: str) -> dict[str, Any]:
        return (self._get(f"/onchain/networks/solana/tokens/{mint}/info").get("data", {})
                .get("attributes", {}) or {})

    def token_price(self, mint: str) -> float | None:
        data = self._get(f"/onchain/simple/networks/solana/token_price/{mint}")
        return _f((((data.get("data") or {}).get("attributes") or {}).get("token_prices") or {}).get(mint))

    def pools(self, mint: str) -> list[dict[str, Any]]:
        data = self._get(f"/onchain/networks/solana/tokens/{mint}/pools", {"page": 1})
        rows = []
        for item in data.get("data", []):
            attrs = item.get("attributes", {}) or {}
            rel = item.get("relationships", {}) or {}
            rows.append({
                "address": attrs.get("address", ""),
                "name": attrs.get("name", ""),
                "dex": ((rel.get("dex", {}).get("data") or {}).get("id", "") or ""),
                "quote_token": ((rel.get("quote_token", {}).get("data") or {}).get("id", "") or "").split("_", 1)[-1],
                "reserve_usd": _f(attrs.get("reserve_in_usd")),
                "volume_h24": _f((attrs.get("volume_usd") or {}).get("h24")),
                "base_price_usd": _f(attrs.get("base_token_price_usd")),
                "change_h24": _f((attrs.get("price_change_percentage") or {}).get("h24")),
                "created_at": attrs.get("pool_created_at", ""),
                "tx_h24": (attrs.get("transactions") or {}).get("h24", {}) or {},
                "buyers_h24": (((attrs.get("transactions") or {}).get("h24") or {}).get("buyers")),
                "sellers_h24": (((attrs.get("transactions") or {}).get("h24") or {}).get("sellers")),
            })
        rows.sort(key=lambda row: row["reserve_usd"] or 0, reverse=True)
        return rows

    def pool_trades(self, pool: str, min_usd: int = 200) -> list[dict[str, Any]]:
        data = self._get(f"/onchain/networks/solana/pools/{pool}/trades",
                         {"trade_volume_in_usd_greater_than": min_usd})
        rows = []
        for item in data.get("data", []):
            attrs = item.get("attributes", {}) or {}
            rows.append({
                "kind": attrs.get("kind", ""),
                "volume_usd": _f(attrs.get("volume_in_usd")),
                "trader": attrs.get("tx_from_address", ""),
                "tx": attrs.get("tx_hash", ""),
                "time": attrs.get("block_timestamp", ""),
            })
        return rows

    def top_holders(self, mint: str, holders: int = 10) -> list[dict[str, Any]]:
        payload = self._get(f"/onchain/networks/solana/tokens/{mint}/top_holders", {"holders": holders})
        node = payload.get("data") or {}
        rows = []
        for item in ((node.get("attributes") or {}).get("holders") if isinstance(node, dict) else node) or []:
            rows.append({
                "rank": item.get("rank"),
                "address": item.get("address", ""),
                "label": item.get("label"),
                "percentage": _f(item.get("percentage")),
                "value_usd": _f(item.get("value")),
            })
        return rows

    def wallet_balances(self, address: str) -> list[dict[str, Any]]:
        payload = self._get(f"/onchain/wallets/{address}/balances", {"networks": "solana"}, ttl=45)
        node = payload.get("data") or {}
        items = (node.get("attributes") or {}).get("balances") if isinstance(node, dict) else node
        rows = []
        for item in items or []:
            token = item.get("token") or {}
            rows.append({
                "mint": token.get("address", ""),
                "symbol": token.get("symbol", ""),
                "name": token.get("name", ""),
                "amount": _f(item.get("balance")),
                "value_usd": _f(item.get("value_usd")),
            })
        return rows

    def news(self, page: int = 1) -> list[dict[str, Any]]:
        data = self._get("/news", {"page": page})
        items = data if isinstance(data, list) else data.get("data", [])
        rows = []
        for item in items:
            attrs = item.get("attributes", item) or {}
            rows.append({
                "title": attrs.get("title", ""),
                "url": attrs.get("url", ""),
                "source": attrs.get("news_site") or attrs.get("source_name") or "",
                "published": attrs.get("created_at") or attrs.get("posted_at") or "",
                "coins": attrs.get("related_coin_ids") or [],
            })
        return rows

    def search(self, query: str) -> dict[str, Any]:
        return self._get("/search", {"query": query})


def quote_symbol(mint: str) -> str:
    return "SOL" if mint == SOL_MINT else ("USDC" if mint == USDC_MINT else "")
