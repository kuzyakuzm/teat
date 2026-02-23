#!/usr/bin/env python3
"""Semi-manual OSINT pipeline for finding token holders >= USD threshold.

Uses only public APIs and generates review-friendly CSV/JSON outputs.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from dataclasses import dataclass, asdict
from typing import Any
from urllib.parse import quote_plus, urlencode
from urllib.request import Request, urlopen



SCAN_HOSTS = {
    "ethereum": "https://api.etherscan.io/api",
    "arbitrum": "https://api.arbiscan.io/api",
    "base": "https://api.basescan.org/api",
}


def _safe_get(d: dict[str, Any], keys: list[str], default: Any = None) -> Any:
    cur: Any = d
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


@dataclass
class Holder:
    address: str
    token_amount: float
    usd_value: float
    ens_name: str | None = None
    opensea_username: str | None = None
    opensea_bio: str | None = None
    snapshot_member_of_spaces: int = 0
    snapshot_votes: int = 0
    lens_handle: str | None = None
    lens_bio: str | None = None

    def google_queries(self) -> list[str]:
        quoted = quote_plus(self.address)
        return [
            f'https://www.google.com/search?q="{quoted}"',
            f'https://www.google.com/search?q="{quoted}"+telegram',
            f'https://www.google.com/search?q="{quoted}"+discord',
        ]


class OSINTHolderFinder:
    def __init__(
        self,
        chain: str,
        token_address: str,
        min_usd: float,
        limit: int,
        delay_s: float,
        scan_api_key: str | None,
        coingecko_id: str | None,
    ) -> None:
        self.chain = chain.lower()
        self.token_address = token_address
        self.min_usd = min_usd
        self.limit = limit
        self.delay_s = delay_s
        self.scan_api_key = scan_api_key or ""
        self.coingecko_id = coingecko_id

        if self.chain not in SCAN_HOSTS and self.chain != "solana":
            raise ValueError(
                "Unsupported chain. Use one of: ethereum, arbitrum, base, solana"
            )

    def run(self) -> list[Holder]:
        token_price = self.fetch_price_usd()
        holders = self.fetch_holders(token_price)
        enriched = []
        for h in holders:
            enriched.append(self.enrich_holder(h))
            time.sleep(self.delay_s)
        return enriched

    def _get_json(self, url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> dict[str, Any]:
        full_url = f"{url}?{urlencode(params)}" if params else url
        req = Request(full_url, headers=headers or {})
        with urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _post_json(self, url: str, payload: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
        merged_headers = {"Content-Type": "application/json"}
        if headers:
            merged_headers.update(headers)
        req = Request(url, data=json.dumps(payload).encode("utf-8"), headers=merged_headers, method="POST")
        with urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def fetch_price_usd(self) -> float:
        if self.chain == "solana":
            if not self.coingecko_id:
                raise ValueError("For solana tokens, pass --coingecko-id")
            url = (
                "https://api.coingecko.com/api/v3/simple/price"
                f"?ids={quote_plus(self.coingecko_id)}&vs_currencies=usd"
            )
            data = self._get_json(url)
            price = _safe_get(data, [self.coingecko_id, "usd"])
            if not price:
                raise RuntimeError(f"No price from CoinGecko for id={self.coingecko_id}")
            return float(price)

        # EVM: CoinGecko token price by contract
        platform = {
            "ethereum": "ethereum",
            "arbitrum": "arbitrum-one",
            "base": "base",
        }[self.chain]
        url = (
            "https://api.coingecko.com/api/v3/simple/token_price/"
            f"{platform}?contract_addresses={self.token_address}&vs_currencies=usd"
        )
        data = self._get_json(url)
        price = _safe_get(data, [self.token_address.lower(), "usd"])
        if not price:
            raise RuntimeError("No token price from CoinGecko")
        return float(price)

    def fetch_holders(self, price_usd: float) -> list[Holder]:
        if self.chain == "solana":
            return self.fetch_solana_holders(price_usd)
        return self.fetch_evm_holders(price_usd)

    def fetch_evm_holders(self, price_usd: float) -> list[Holder]:
        host = SCAN_HOSTS[self.chain]
        params = {
            "module": "token",
            "action": "tokenholderlist",
            "contractaddress": self.token_address,
            "page": 1,
            "offset": self.limit,
            "apikey": self.scan_api_key,
        }
        data = self._get_json(host, params=params)
        result = data.get("result", [])
        if not isinstance(result, list):
            raise RuntimeError(f"Could not fetch holders: {data}")

        holders: list[Holder] = []
        for item in result:
            raw_balance = float(item.get("TokenHolderQuantity", 0))
            decimals = int(item.get("TokenDecimal", 18))
            token_amount = raw_balance / (10 ** decimals)
            usd_value = token_amount * price_usd
            if usd_value >= self.min_usd:
                holders.append(
                    Holder(
                        address=item.get("TokenHolderAddress", ""),
                        token_amount=token_amount,
                        usd_value=usd_value,
                    )
                )
        return holders

    def fetch_solana_holders(self, price_usd: float) -> list[Holder]:
        # Public endpoint; for larger runs consider paid Solscan plan.
        url = (
            "https://public-api.solscan.io/token/holders"
            f"?tokenAddress={self.token_address}&offset=0&limit={self.limit}"
        )
        data = self._get_json(url, headers={"accept": "application/json"})
        holders: list[Holder] = []
        for item in data.get("data", []):
            token_amount = float(item.get("amount", 0))
            usd_value = token_amount * price_usd
            if usd_value >= self.min_usd:
                holders.append(
                    Holder(
                        address=item.get("owner", ""),
                        token_amount=token_amount,
                        usd_value=usd_value,
                    )
                )
        return holders

    def enrich_holder(self, holder: Holder) -> Holder:
        addr = holder.address
        if addr.startswith("0x"):
            holder.ens_name = self.fetch_ens(addr)
            holder.opensea_username, holder.opensea_bio = self.fetch_opensea_profile(addr)
            s_spaces, s_votes = self.fetch_snapshot_stats(addr)
            holder.snapshot_member_of_spaces = s_spaces
            holder.snapshot_votes = s_votes
            holder.lens_handle, holder.lens_bio = self.fetch_lens_profile(addr)
        return holder

    def fetch_ens(self, address: str) -> str | None:
        query = {
            "query": """
            query($id: ID!) {
              account(id: $id) {
                domains(first: 1) { name }
              }
            }
            """,
            "variables": {"id": address.lower()},
        }
        try:
            data = self._post_json("https://api.thegraph.com/subgraphs/name/ensdomains/ens", payload=query)
            return _safe_get(data, ["data", "account", "domains", 0, "name"])
        except Exception:
            return None

    def fetch_opensea_profile(self, address: str) -> tuple[str | None, str | None]:
        # Public endpoint works with optional API key.
        url = f"https://api.opensea.io/api/v2/accounts/{address}"
        headers = {}
        api_key = os.getenv("OPENSEA_API_KEY")
        if api_key:
            headers["x-api-key"] = api_key
        try:
            data = self._get_json(url, headers=headers)
            return data.get("username"), data.get("bio")
        except Exception:
            return None, None

    def fetch_snapshot_stats(self, address: str) -> tuple[int, int]:
        query = {
            "query": """
            query($voter: String!) {
              votes(first: 1000, where: { voter: $voter }) { id }
              follows(where: { follower: $voter }) { space { id } }
            }
            """,
            "variables": {"voter": address.lower()},
        }
        try:
            data = self._post_json("https://hub.snapshot.org/graphql", payload=query)
            votes = _safe_get(data, ["data", "votes"], []) or []
            follows = _safe_get(data, ["data", "follows"], []) or []
            return len({v.get("id") for v in votes}), len({f.get("space", {}).get("id") for f in follows})
        except Exception:
            return 0, 0

    def fetch_lens_profile(self, address: str) -> tuple[str | None, str | None]:
        query = {
            "query": """
            query($address: EvmAddress!) {
              defaultProfile(request: {for: $address}) {
                handle { localName }
                metadata { bio }
              }
            }
            """,
            "variables": {"address": address},
        }
        try:
            data = self._post_json("https://api.lens.xyz", payload=query)
            profile = _safe_get(data, ["data", "defaultProfile"], {}) or {}
            handle = _safe_get(profile, ["handle", "localName"])
            bio = _safe_get(profile, ["metadata", "bio"])
            return handle, bio
        except Exception:
            return None, None


def write_outputs(rows: list[Holder], output_prefix: str) -> tuple[str, str]:
    json_path = f"{output_prefix}.json"
    csv_path = f"{output_prefix}.csv"

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump([asdict(r) | {"google_queries": r.google_queries()} for r in rows], f, ensure_ascii=False, indent=2)

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "address",
                "token_amount",
                "usd_value",
                "ens_name",
                "opensea_username",
                "opensea_bio",
                "snapshot_member_of_spaces",
                "snapshot_votes",
                "lens_handle",
                "lens_bio",
                "google_dork_1",
                "google_dork_2",
                "google_dork_3",
            ]
        )
        for r in rows:
            g = r.google_queries()
            writer.writerow(
                [
                    r.address,
                    f"{r.token_amount:.6f}",
                    f"{r.usd_value:.2f}",
                    r.ens_name or "",
                    r.opensea_username or "",
                    r.opensea_bio or "",
                    r.snapshot_member_of_spaces,
                    r.snapshot_votes,
                    r.lens_handle or "",
                    r.lens_bio or "",
                    g[0],
                    g[1],
                    g[2],
                ]
            )

    return json_path, csv_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Semi-manual OSINT holder finder (public data only)."
    )
    parser.add_argument("--chain", required=True, choices=["ethereum", "arbitrum", "base", "solana"])
    parser.add_argument("--token-address", required=True, help="Contract/mint address")
    parser.add_argument("--min-usd", type=float, default=1000, help="Minimum USD value filter")
    parser.add_argument("--limit", type=int, default=500, help="How many top holders to fetch")
    parser.add_argument("--delay-s", type=float, default=0.2, help="Rate-limit friendly delay between enrich calls")
    parser.add_argument("--scan-api-key", default=os.getenv("SCAN_API_KEY"), help="Etherscan/Arbiscan/Basescan API key")
    parser.add_argument("--coingecko-id", default=None, help="Required for Solana token price lookup")
    parser.add_argument("--output-prefix", default="holders_osint", help="Output file prefix")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    finder = OSINTHolderFinder(
        chain=args.chain,
        token_address=args.token_address,
        min_usd=args.min_usd,
        limit=args.limit,
        delay_s=args.delay_s,
        scan_api_key=args.scan_api_key,
        coingecko_id=args.coingecko_id,
    )
    rows = finder.run()
    json_path, csv_path = write_outputs(rows, args.output_prefix)

    print(f"Found {len(rows)} holders >= ${args.min_usd:.2f}")
    print(f"Saved: {json_path}")
    print(f"Saved: {csv_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
