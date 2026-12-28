"""Replay the regression suite over one real MCP connection, without a language model."""

import asyncio
import json
import os
from pathlib import Path

from lgx_route_agent.agent import Agent, parse_trip
from lgx_route_agent.transport import PlanningError, connect
from lgx_route_agent.types import Trace


async def main() -> int:
    scenarios = json.loads(Path(__file__).with_name("walks.json").read_text(encoding="utf-8"))
    passed = 0
    async with connect(os.getenv("LGX_ROUTE_MCP", "lgx-route-mcp")) as tools:
        for case in scenarios:
            try:
                choices = list(case.get("choose", []))
                agent = Agent(
                    tools, (lambda *_, queue=choices: queue.pop(0)) if choices else None
                )
                report = await agent.compare(parse_trip(case["query"]), case["closed"])
                Trace.model_validate_json(
                    report.model_dump_json(by_alias=True, exclude_none=True)
                )
                route = report.selected
                actual = (route.meters, route.stairs) if route.found else (None, None)
                ok = (
                    not choices
                    and "error" not in case
                    and actual == (case["meters"], case["stairs"])
                )
                detail = str(actual)
            except PlanningError as exc:
                detail = str(exc)
                ok = "error" in case and case["error"] in detail
            passed += int(ok)
            print("PASS" if ok else "FAIL", case["query"], case["closed"], detail)
    print(f"{passed}/{len(scenarios)}")
    return 0 if passed == len(scenarios) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
