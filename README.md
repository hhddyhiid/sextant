# Sextant

**An agent that investigates a Solana token and shows its work.**

Give Sextant a mint address. It runs a loop of eight tools over CoinGecko's on-chain data and the Solana RPC, picking
each next step from what the last one found, and ends with a memo: a verdict, the claims that support it, the red flags
it found, the things it cannot know — and under all of it, every reading it used with the endpoint it came from and the
second it was read.

- Live app → **https://check.amerb.com/sextant/**
- Demo video (2 min 15 s) → **https://check.amerb.com/sextant/demo.mp4**
- Any token as JSON → `https://check.amerb.com/sextant/api/investigate/<mint>`
- A saved run → `https://check.amerb.com/sextant/report/<run_id>` (every memo carries its own permalink)

![The ticket](docs/screenshots/1-home.png)

| The live trace | The verdict and its claims |
|---|---|
| ![Trace](docs/screenshots/2-trace.png) | ![Verdict](docs/screenshots/3-verdict.png) |

| The evidence table |
|---|
| ![Evidence](docs/screenshots/4-evidence.png) |

---

## The problem

A wallet screen shows a price. It cannot show you **who** is trading the token, whether the supply can still be
increased tomorrow, whether one wallet is behind most of the volume, or what else the wallet behind that volume holds.
Those are the questions that decide whether a long-tail token is an asset or a number on a screen — and the data to
answer them exists, spread over a dozen endpoints.

What does not exist is a way to *check the answer*. A score without its inputs is a number you have to trust. Sextant is
built the other way round: the agent reads, the memo argues, and every sentence in it points at the reading that
supports it.

## What the page says

For one address it prints:

- **The live trace** — one row per tool call, with the reason it was chosen above it and how long it took. The trace is
  the agent's own decision log, so a reader can see not only what it did but what it chose *not* to do.
- **The verdict** — a 0–100 risk score, a label (`investigable` / `caution` / `avoid`) and one sentence. The red flags
  and notes beside it are the terms that produced the score, spelled out; nothing in it is a black box.
- **What the evidence says** — the claims, each printed with the evidence keys behind it as chips, so a claim can be
  traced to the rows it came from.
- **Red flags, worth knowing, what this cannot know, what would change the call** — the last two matter as much as the
  first: holder labels are CoinGecko's, not identities, and the deployer's history is outside the data.
- **The evidence table** — key, reading, value, source endpoint, and timestamp per reading. Copy a row into a
  spreadsheet and the verdict can be rebuilt by hand.
- **A permalink** to the saved run, and a link to the token on Solscan.

Every score, label and judgment is Sextant's own reading of CoinGecko's data, not a CoinGecko field, and the page says
so in its footer. Nothing here is financial advice; no transaction is built, signed or sent, and no wallet is connected.

## The loop chooses its own next step

This is what makes it an agent rather than a dashboard: the tools that run depend on the answers. The rules are short
enough to read, and each one is printed in the trace as the reason for the call it produced.

| Rule (evaluated in order) | Tool |
|---|---|
| Nothing read yet | `token_info` — CoinGecko: name, GT score, holders, top-10 share, live authorities |
| No pools yet | `pools` — every pool's reserve, 24h volume, age, and the deepest one |
| No trades yet | `pool_flow` — the recent trades in the two deepest pools: buys, sells, net, largest trade, busiest wallet |
| Liquidity < $150k **or** top-10 ≥ 25 % | `top_holders` — the ten largest accounts and their labels |
| One wallet did ≥ 30 % of the window's volume | `wallet_profile` on that wallet — what else it holds, how much of it CoinGecko cannot price |
| …or the largest holder owns ≥ 8 % and no wallet has been profiled yet | `wallet_profile` on that holder |
| Always, unless already done | `mint_on_chain` — supply, decimals and live authorities from the mint account itself |
| Anything written about this coin | `news` — CoinGecko headlines, matched on the coin id |
| Always, last | `slot` — the chain's own clock, so the memo has a timestamp it did not write itself |

A $40M token with clean authorities and spread-out flow gets six calls and stops. A thin token with one wallet behind
its volume gets the holder table and then that wallet's portfolio — which is exactly where the interesting answer was.
The loop is capped at nine steps.

**What it does when a call fails.** Every step in the trace carries its own status — `ok`, `partial` (the call answered
but part of the reading was not there, such as a quiet book with no trades above the floor) or `error` — and the run
ends with a printed stop reason: *applicable checks completed*, *evidence incomplete* (naming the check) or *step limit
reached*. A failed call never becomes a finding: the checks panel shows what the run needed and what it got, and if one
of the required reads is missing the memo returns **not concluded** and no score. The two tests
`test_missing_chain_read_withholds_the_verdict` and `test_unpriced_holdings_are_an_unknown_not_a_flag` pin that
behaviour offline, with the outage injected rather than fetched.

**What the last step does not prove.** `getSlot` returns a slot number, not a wall-clock time, and it says nothing about
when the earlier CoinGecko readings were valid; the evidence table prints each reading's own timestamp instead.

## How the CoinGecko API is used

CoinGecko is the whole market layer: without it there are no pools, no trades, no holders, no words. Each run makes
these calls (with a 60 s in-process cache, so a re-run of the same token in the demo reads identical numbers):

| Endpoint | What Sextant does with it |
|---|---|
| `/onchain/networks/solana/tokens/{mint}/info` | Name, symbol, GT score, holder count, holder distribution (`top_10`), the CoinGecko coin id used to match news, and the mint/freeze authority values used for the cross-check |
| `/onchain/networks/solana/tokens/{mint}/pools` | Liquidity (`reserve_in_usd` summed), 24h volume, pool count, deepest pool, pool age — the basis of the liquidity, turnover and age checks |
| `/onchain/networks/solana/pools/{pool}/trades?trade_volume_in_usd_greater_than=…` | The actual trades in the two deepest pools: buy/sell split, net flow, largest single trade, distinct wallets, and the busiest wallet's share |
| `/onchain/networks/solana/tokens/{mint}/top_holders?holders=10` | The ten largest accounts, their percentages and CoinGecko's labels ("Wallet 3", "LP") — run only when the concentration rule fires, and then compared with the distribution field |
| `/onchain/wallets/{address}/balances?networks=solana` | The profiled wallet's other holdings, priced — and how many of its tokens CoinGecko cannot price, which is the shape of an airdrop farmer |
| `/news?page=1` | Headlines matched to the coin id, so a run can say "nothing was written about it" rather than nothing at all |

The key is read from the environment on the server and never reaches the browser: every CoinGecko call is made
server-side and the repository contains no key. Leaked keys are an automatic disqualification in this hackathon, so the
`.env` is git-ignored and `.env.example` ships empty.

## How Solana is used

Sextant reads the chain itself, as a **second witness** for the facts that matter most, and uses the chain's clock for
the run:

- **`getAccountInfo` (jsonParsed) on the mint** — supply, decimals, mint authority and freeze authority, read from the
  mint account rather than from an index. The memo prints both: what CoinGecko says and what the chain says. A
  disagreement becomes a red flag instead of a choice; agreement is what lets the memo say "no mint or freeze authority
  is live on the mint, **confirmed on chain**".
- **`getSlot`** — every memo is stamped with the slot it was written at, in the header and in the stored run, so a
  reader knows which moment of the chain they are looking at.
- **Base58 validation** of the address before anything is fetched (`sextant/solana.py:is_base58_address`), so a typo is
  a 400 from the form rather than a mystery upstream error.
- **A list of RPC endpoints** (`SOLANA_RPCS`, comma-separated) is tried in order, so a rate-limited public endpoint is
  not a dead run.

There is no wallet connection and no signature: Sextant is the reading step before any position decision, not a
transaction. The Solana identity of the token itself — the mint, its authorities, its supply — is the onchain data the
product is built on.

## The verdict, in the open

The score is additive and capped at 100. Every term corresponds to one sentence a reader can check in the evidence
table:

| Signal | Points | How it is read |
|---|---|---|
| Mint authority live | +25 | a live mint authority can increase supply at will |
| Freeze authority live | +15 | a live freeze authority can stop transfers |
| Top-10 holder share | +20 at ≥ 50 %, +10 at ≥ 30 % | CoinGecko distribution, cross-checked against the holder rows |
| Pool liquidity | +25 under $25k, +10 under $100k | sum of `reserve_in_usd` over the pools CoinGecko returned for the token |
| Turnover | +10 at ≥ 3× | 24h volume over pool liquidity — the book being churned |
| One wallet's share of fetched volume | +15 at ≥ 50 %, +8 at ≥ 35 % | trades above a $200 floor in the two busiest pools; the window is printed next to the number |
| Profiled wallet with ≥ 20 unpriced tokens | 0 | reported as an unknown: CoinGecko returned those holdings without a price, and the cause is not in the data (see *What the numbers can and cannot say*) |

`investigable` under 25, `caution` under 55, otherwise `avoid`. When a required check is missing — no token record, no
pool data, no mint account read, or no holder table — the run returns **not concluded** with no score at all, and says
which check was missing; a score built on a missing check would read as a conclusion the evidence does not support. The
label is Sextant's; the readings under it are CoinGecko's and the chain's.

**The number guard.** Every number in the memo is built from the readings, and every number in it is checked against
the set of numbers those readings contain (`sextant/memo.py:unsupported_numbers`); a claim that states a number no
reading holds is printed with an `unverified numbers:` line. The same guard polices the optional language layer: with
`OPENAI_API_KEY` set, a model may phrase the closing paragraph, and if it writes a number the evidence does not contain
its text is thrown away and the deterministic wording stands. On the public deployment the language layer is off, so
what a reader sees is entirely computed.

## Run it

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # put your CoinGecko pro (Analyst) API key in COINGECKO_API_KEY
python3 app.py                # http://127.0.0.1:8814
```

`.env.example`:

```
# CoinGecko pro (Analyst) key. Required.
COINGECKO_API_KEY=

# Optional: a Solana RPC endpoint (comma-separated list is fine)
SOLANA_RPCS=https://api.mainnet-beta.solana.com

# Optional language layer. Without it the agent still runs and writes the memo itself;
# with it, a model may phrase the closing paragraph and every number it writes is verified.
OPENAI_API_KEY=
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-5-mini

CACHE_TTL=60
PORT=8814
HOST=127.0.0.1
```

Optional overrides not in the example: `DB_PATH` (default `data/sextant.db`), `DEMO_MINTS` (the three chips on the front
page), `HTTP_TIMEOUT`, `COINGECKO_BASE`.

Tests — 18, no network. They exercise the planner's ordering rules, the base58 check, the number guard (invented and
rounded numbers alike), and the verdict arithmetic on synthetic evidence:

```bash
python3 -m pytest -q
```

Deploy (systemd + gunicorn behind an existing nginx):

```bash
python3 build/longtail/deploy.py sextant 8814     # from the workspace root
```

`ops/shots.py` re-takes the screenshots against the deployed site; `ops/demo.py prepare|audio|record|build` records the
demo video, narrating the memo with the sentences it actually contains.

## Method and limits, in short

The parts a reader should disagree with if they want to:

- **One moment.** Every number is a snapshot, and every reading carries the second it was taken and the latest at slot
  level. The stored run keeps that snapshot; the permalink replays it.
- **Holder labels are CoinGecko's.** "Wallet 3" and "LP" are what CoinGecko calls an account; a labelled exchange wallet
  is not the team, and an unlabelled one is not a rug.
- **Six checks, not six certainties.** The score weighs what is measurable. It cannot see the deployer's history,
  whether the token is a copy of another, or what a wallet intends.
- **Absence is reported as unknown.** A missing holder table, a pool with no trades above the size floor, or an
  unreadable mint account is written into "what this cannot know" instead of being scored as clean.
- **Trade window.** `pool_flow` reads the most recent trades above a $200 floor in the two deepest pools — a window, not
  a history.
- **Not advice, and not a transaction.** No wallet connection, nothing signed, nothing sent.

## Attribution

Market, pool, trade and holder data provided by [CoinGecko](https://www.coingecko.com/en/api) (on-chain data by
GeckoTerminal) · mint state and slot read from the Solana RPC.

The verdict, the score, the claims and every label are Sextant's own calculations, not CoinGecko fields.

Built for the CoinGecko × Superteam **Long Tail** hackathon, **AI Agents with CoinGecko Data** track, 1–15 December
2026. New work, started 11 December 2026; no earlier project was reused.

## Layout

```
app.py                     Flask routes: the ticket, the SSE stream, the saved report, the JSON API, healthz
sextant/agent.py           the planner: which tool runs next, and why
sextant/tools.py           the eight tools; each returns a summary, citable evidence and the facts the planner uses
sextant/memo.py            verdict, claims, red flags, unknowns, and the number guard
sextant/verify.py          the optional language layer and the check that rejects invented numbers
sextant/coingecko.py       CoinGecko pro client, plain dicts, 60 s cache
sextant/solana.py          RPC reads (mint account, slot), endpoint fallback, base58 validation
sextant/http.py            the JSON client and its error type
templates/ static/         the page, the memo partial, the report, the live-trace client
tests/                     planner, address check, number guard, verdict
ops/demo.py                records the demo video against the live site
ops/shots.py               re-takes the README screenshots
```
