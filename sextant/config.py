"""Configuration. Every secret comes from the environment."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

COINGECKO_BASE = os.getenv("COINGECKO_BASE", "https://pro-api.coingecko.com/api/v3").rstrip("/")
COINGECKO_API_KEY = os.getenv("COINGECKO_API_KEY", "").strip()
SOLANA_RPCS = tuple(u.strip() for u in os.getenv("SOLANA_RPCS", "https://api.mainnet-beta.solana.com").split(",") if u.strip())
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "15"))
CACHE_TTL = float(os.getenv("CACHE_TTL", "60"))

# Optional language layer. The agent works without it; with it, a model may only
# phrase the evidence, and every number it writes is checked against the evidence first.
LLM_BASE = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
LLM_KEY = os.getenv("OPENAI_API_KEY", "").strip()
LLM_MODEL = os.getenv("OPENAI_MODEL", "gpt-5-mini")

DB_PATH = Path(os.getenv("DB_PATH", str(ROOT / "data" / "sextant.db")))
PORT = int(os.getenv("PORT", "8814"))
HOST = os.getenv("HOST", "127.0.0.1")

SOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

# Tokens the front page offers: names readers know, so the agent's first answer is comparable.
DEMO_MINTS = tuple(m.strip() for m in os.getenv("DEMO_MINTS", ",".join([
    "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",   # Bonk
    "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm",   # dogwifhat
    "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",    # Jupiter
])).split(",") if m.strip())
