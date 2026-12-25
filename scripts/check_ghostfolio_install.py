"""Exercise a real disposable Ghostfolio server using only Docker and Python 3.11+.

Run from a trusted checkout. All services are in a new isolated Compose project.
There are no published ports, personal credentials, existing accounts or model calls.
"""

import asyncio
import json
import os
import secrets
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

IMAGE = "ghostfolio/ghostfolio:3.107.0"


def compose_project(root):
    db = secrets.token_hex(24)
    cache = secrets.token_hex(24)
    return {
        "services": {
            "postgres": {
                "image": "postgres:15-alpine",
                "environment": {
                    "POSTGRES_USER": "test",
                    "POSTGRES_PASSWORD": db,
                    "POSTGRES_DB": "test",
                },
                "healthcheck": {
                    "test": ["CMD", "pg_isready", "-U", "test"],
                    "interval": "3s",
                    "retries": 30,
                },
            },
            "redis": {
                "image": "redis:8-alpine",
                "command": ["redis-server", "--requirepass", cache],
                "environment": {"REDISCLI_AUTH": cache},
                "healthcheck": {
                    "test": ["CMD", "redis-cli", "ping"],
                    "interval": "3s",
                    "retries": 30,
                },
            },
            "ghostfolio": {
                "image": IMAGE,
                "init": True,
                "environment": {
                    "DATABASE_URL": f"postgresql://test:{db}@postgres:5432/test?schema=public",
                    "REDIS_HOST": "redis",
                    "REDIS_PORT": "6379",
                    "REDIS_PASSWORD": cache,
                    "ACCESS_TOKEN_SALT": secrets.token_hex(32),
                    "JWT_SECRET_KEY": secrets.token_hex(32),
                },
                "depends_on": {
                    name: {"condition": "service_healthy"} for name in ("redis", "postgres")
                },
                "healthcheck": {
                    "test": ["CMD", "curl", "-f", "http://localhost:3333/api/v1/health"],
                    "interval": "4s",
                    "timeout": "5s",
                    "retries": 45,
                },
            },
            "probe": {
                "build": {"context": str(root), "dockerfile": "Dockerfile.backend"},
                "environment": {
                    "DISPOSABLE_GHOSTFOLIO": "1",
                    "LANGSMITH_TRACING": "false",
                    "LANGCHAIN_TRACING_V2": "false",
                    "OPENAI_API_KEY": "",
                },
            },
        },
        "networks": {"default": {"internal": True}},
    }


async def exercise():
    import httpx

    if os.getenv("DISPOSABLE_GHOSTFOLIO") != "1" or os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("Only run the probe inside its isolated Compose service")
    base = "http://ghostfolio:3333"
    owner = secrets.token_hex(32)
    async with httpx.AsyncClient(base_url=base, timeout=30, trust_env=False) as broker:
        signup = (await broker.post("/api/v1/user", json={})).raise_for_status().json()
        broker.headers["Authorization"] = "Bearer " + signup["authToken"]
        os.environ.update(
            API_ACCESS_TOKEN=owner,
            GHOSTFOLIO_API_URL=base,
            GHOSTFOLIO_ACCESS_TOKEN=signup["accessToken"],
            USE_MOCK_DATA="false",
        )
        from src.api.ghostfolio import check_ghostfolio
        from src.api.routes import app
        from src.tools.portfolio_analysis import portfolio_analysis
        from src.tools.transaction_categorize import transaction_categorize
        from src.utils.config import get_settings

        config = get_settings()
        assert not config.model_ready and not config.use_mock_data
        rejected = await check_ghostfolio(
            config.model_copy(update={"ghostfolio_access_token": secrets.token_hex(32)})
        )
        assert rejected["status"] == "rejected"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as agent:
            assert (await agent.post("/ghostfolio/check")).status_code == 401
            agent.headers["Authorization"] = "Bearer " + owner
            empty = (await agent.post("/ghostfolio/check")).raise_for_status().json()
            assert empty["status"] == "empty"
            assert (await agent.post("/chat", json={"message": "My balance?"})).status_code == 403
            assert (await agent.get("/portfolio")).status_code == 403
            print("Passed empty portfolio, rejected login and keyless boundaries.", flush=True)

            (
                await broker.put("/api/v1/user/setting", json={"baseCurrency": "EUR"})
            ).raise_for_status()
            ids = {}
            symbol = "Example verification fund"
            for name, cash, quantity, price, fee, age in [
                ("Brokerage", 125, 6, 185, 2, 11),
                ("Retirement", 30, 4, 170, 1, 5),
            ]:
                account = (
                    (
                        await broker.post(
                            "/api/v1/account",
                            json={
                                "name": name,
                                "balance": cash,
                                "currency": "EUR",
                                "platformId": None,
                            },
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                ids[name] = account["id"]
                activity = (
                    (
                        await broker.post(
                            "/api/v1/activities",
                            json={
                                "accountId": account["id"],
                                "type": "BUY",
                                "symbol": symbol,
                                "unitPrice": price,
                                "quantity": quantity,
                                "fee": fee,
                                "currency": "EUR",
                                "dataSource": "MANUAL",
                                "assetClass": "EQUITY",
                                "assetSubClass": "STOCK",
                                "date": (datetime.now(UTC) - timedelta(days=age)).strftime(
                                    "%Y-%m-%dT12:00:00.000Z"
                                ),
                                "updateAccountBalance": False,
                            },
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                symbol = activity["assetProfile"]["symbol"]

            prices = [
                {
                    "date": (datetime.now(UTC) - timedelta(days=i)).date().isoformat(),
                    "marketPrice": 185 if i >= 6 else 170,
                }
                for i in range(12, -1, -1)
            ]
            (
                await broker.post(
                    "/api/v1/market-data/MANUAL/" + symbol, json={"marketData": prices}
                )
            ).raise_for_status()
            # Wait for Ghostfolio's asynchronous snapshot refresh before testing its adapter.
            for _ in range(45):
                details = (
                    (
                        await broker.get(
                            "/api/v1/portfolio/details",
                            params={"range": "max", "withMarkets": "true"},
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                if (
                    not details.get("hasError")
                    and details["summary"].get("filteredValueInBaseCurrency") == 1855
                ):
                    break
                await asyncio.sleep(1)
            else:
                raise RuntimeError("Ghostfolio did not finish refreshing the sample inventory")
            status = (await agent.post("/ghostfolio/check")).raise_for_status().json()
            assert set(status) == {"status", "next_step"} and status["status"] == "connected"
            assert (await agent.get("/auth/session")).status_code == 200

        # Use the server-side adapter directly to compare fixture values. The UI stays gated.
        for name, qty, cash, expected, loss, fees, count in [
            ("all", 10, 155, 1855, -93, 3, 2),
            ("Brokerage", 6, 125, 1145, -92, 2, 1),
            ("Retirement", 4, 30, 710, -1, 1, 1),
        ]:
            arguments = {"account_id": ids[name]} if name != "all" else {}
            values = await portfolio_analysis.ainvoke(arguments)
            assert values["currency"] == "EUR" and not values["is_mock"]
            assert values["total_value"] == expected and values["cash_balance"] == cash
            assert values["investments"] == qty * 170 and len(values["holdings"]) == 1
            assert values["holdings"][0]["quantity"] == qty
            assert values["performance"]["absolute_change"] == loss
            assert values["performance"]["relative_change"] < 0
            tx = await transaction_categorize.ainvoke(arguments)
            assert tx.total_transactions == count and tx.total_fees == fees and tx.currency == "EUR"
            print(f"Passed {name} with {qty} shares, EUR {expected} total and EUR {loss} change.")


def main():
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as work:
        compose = Path(work) / "compose.json"
        compose.write_text(json.dumps(compose_project(root)), encoding="utf-8")
        command = [
            "docker",
            "compose",
            "-p",
            "gf-check-" + secrets.token_hex(6),
            "-f",
            str(compose),
        ]
        try:
            subprocess.run([*command, "build", "probe"], cwd=work, check=True)
            subprocess.run(
                [*command, "up", "--wait", "--wait-timeout", "240", "ghostfolio"],
                cwd=work,
                check=True,
            )
            subprocess.run(
                [*command, "run", "--no-deps", "--rm", "-T", "probe", "python", "-", "--probe"],
                cwd=work,
                input=Path(__file__).read_bytes(),
                check=True,
                timeout=180,
            )
        finally:
            subprocess.run([*command, "down", "--volumes", "--timeout", "5"], cwd=work, check=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        asyncio.run(exercise())
    elif len(sys.argv) == 1:
        main()
    else:
        raise SystemExit("Usage: python scripts/check_ghostfolio_install.py")
