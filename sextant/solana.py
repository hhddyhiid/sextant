"""Solana RPC: the chain's own answer about the mint, used as a separate witness."""
from __future__ import annotations

from typing import Any

from .config import SOLANA_RPCS
from .http import JsonClient, UpstreamError


class SolanaRpc:
    def __init__(self, http: JsonClient, endpoints: tuple[str, ...] = SOLANA_RPCS):
        self.http = http
        self.endpoints = endpoints or ("https://api.mainnet-beta.solana.com",)

    def call(self, method: str, params: list[Any]) -> Any:
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        error: Exception | None = None
        for endpoint in self.endpoints:
            try:
                data = self.http.post_json(endpoint, payload, source=f"solana:{method}")
            except UpstreamError as exc:
                error = exc
                continue
            if isinstance(data, dict) and data.get("error"):
                err = data["error"]
                error = UpstreamError(f"{method}: {err.get('message', err)}", source=f"solana:{method}",
                                      status=err.get("code"))
                continue
            return data.get("result")
        raise error or UpstreamError(f"{method} unreachable", source=f"solana:{method}")

    def slot(self) -> int:
        return int(self.call("getSlot", []) or 0)

    def mint_state(self, mint: str) -> dict[str, Any]:
        result = self.call("getAccountInfo", [mint, {"encoding": "jsonParsed"}])
        if not result or not result.get("value"):
            raise UpstreamError(f"mint {mint} not on chain", source="solana:getAccountInfo")
        value = result["value"]
        info = ((value.get("data") or {}).get("parsed") or {}).get("info") or {}
        supply = info.get("supply")
        decimals = info.get("decimals")
        return {
            "owner_program": value.get("owner", ""),
            "mint_authority": info.get("mintAuthority"),
            "freeze_authority": info.get("freezeAuthority"),
            "decimals": decimals,
            "supply_raw": supply,
            "supply": (float(supply) / (10 ** int(decimals))) if supply and decimals is not None else None,
            "token_program": ((value.get("data") or {}).get("program") or ""),
        }


def is_base58_address(value: str) -> bool:
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    if not value or not 32 <= len(value) <= 44:
        return False
    number = 0
    for char in value:
        if char not in alphabet:
            return False
        number = number * 58 + alphabet.index(char)
    leading = len(value) - len(value.lstrip("1"))
    body = len(number.to_bytes((number.bit_length() + 7) // 8, "big")) if number else 0
    return body + leading == 32
