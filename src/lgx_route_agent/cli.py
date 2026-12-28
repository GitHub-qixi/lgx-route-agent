"""Console entry point. JSON mode emits exactly one document on stdout."""

import argparse
import asyncio
import io
import os
import sys
from pathlib import Path

import httpx
from pydantic import ValidationError

from .agent import Agent, describe, parse_trip
from .model import plan_with_model
from .transport import PlanningError, connect
from .types import Intent, Trace


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="比较指定路网内的步行路线。默认使用虚构的栖川地图。"
    )
    p.add_argument("query", nargs="?", help="例如「从南站到美术馆，避开台阶」")
    p.add_argument("--from", dest="origin", help="起点名称或 ID")
    p.add_argument("--to", dest="destination", help="终点名称或 ID")
    p.add_argument("--via", help="途经点")
    p.add_argument("--step-free", action="store_true", help="选择无台阶路线")
    p.add_argument("--closed", action="append", default=[], help="封闭路段 ID，可重复")
    p.add_argument(
        "--server",
        default=os.getenv("LGX_ROUTE_MCP", "lgx-route-mcp"),
        help="MCP 可执行文件路径",
    )
    p.add_argument("--network", help="传给服务的自定义路网 JSON 文件")
    p.add_argument("--model", help="明确启用兼容 Chat Completions 的模型及其工具调用")
    p.add_argument("--output", type=Path, help="把调用记录写入新文件")
    p.add_argument("--json", action="store_true", help="只向标准输出写 JSON")
    return p


async def execute(args: argparse.Namespace) -> Trace:
    if args.query and (args.origin or args.destination or args.via):
        raise PlanningError("自然语言输入不能与 --from、--to、--via 混用。")
    if args.model and not args.query:
        raise PlanningError("--model 需要自然语言输入。")
    if not args.query and not (args.origin and args.destination):
        raise PlanningError("请提供一句路线请求，或同时使用 --from 和 --to。")
    async with connect(args.server, args.network) as tools:
        agent = Agent(tools)
        if args.model:
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
                return await plan_with_model(
                    agent, args.query, args.model, args.closed, args.step_free, client
                )
        intent = (
            parse_trip(args.query)
            if args.query
            else Intent(origin=args.origin, destination=args.destination, via=args.via)
        )
        intent.step_free = intent.step_free or args.step_free
        return await agent.compare(intent, args.closed)


def diagnostic(exc: BaseException) -> str:
    if isinstance(exc, BaseExceptionGroup):
        return diagnostic(exc.exceptions[0])
    if isinstance(exc, PlanningError):
        return str(exc)
    if isinstance(exc, ValidationError):
        return "输入或工具返回值不符合约定，请检查参数和路网版本。"
    if isinstance(exc, FileExistsError):
        return "记录文件已经存在，请更换 --output 路径。"
    if isinstance(exc, httpx.HTTPStatusError):
        return f"模型接口返回 HTTP {exc.response.status_code}。"
    if isinstance(exc, httpx.HTTPError):
        return "无法连接模型接口，请检查服务地址和网络。"
    if isinstance(exc, TimeoutError):
        return "工具调用超时。"
    if isinstance(exc, OSError):
        return "无法启动程序或读写文件，请检查路径及权限。"
    return f"运行失败 ({type(exc).__name__})，请检查服务和模型的响应格式。"


def main() -> int:
    # Windows pipes use the system code page unless a UTF-8 encoding is requested.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    try:
        result = asyncio.run(execute(args))
        data = result.model_dump_json(by_alias=True, exclude_none=True, indent=2)
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\n") as file:
                file.write(data + "\n")
        print(data if args.json else describe(result))
        return 0 if result.selected.found else 2
    except KeyboardInterrupt:
        return 130
    except (
        ExceptionGroup,
        PlanningError,
        ValueError,
        OSError,
        httpx.HTTPError,
        LookupError,
        TypeError,
    ) as exc:
        print(diagnostic(exc), file=sys.stderr)
        return 1
