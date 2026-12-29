"""Console entry point. JSON mode emits exactly one document on stdout."""

import argparse
import asyncio
import io
import os
import sys
from importlib.metadata import version
from pathlib import Path

import httpx
from pydantic import ValidationError

from .agent import Agent, describe, map_link, parse_trip, place_label
from .model import plan_with_model
from .transport import PlanningError, connect
from .types import Intent, Place, SearchEvent, Trace


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lgx-route-agent", description="比较指定路网内的步行路线。默认使用虚构的栖川地图。"
    )
    p.add_argument(
        "--version", action="version", version="%(prog)s " + version("lgx-route-agent")
    )
    p.add_argument(
        "--lang", choices=("zh", "en"), default="zh", help="报告、选择提示与地图链接的语言"
    )
    p.add_argument("query", nargs="?", help="例如「从南站到美术馆，避开台阶」")
    p.add_argument("--from", dest="origin", help="起点名称或 ID")
    p.add_argument("--to", dest="destination", help="终点名称或 ID")
    p.add_argument("--via", help="途经点")
    p.add_argument("--step-free", action="store_true", help="选择无台阶路线")
    p.add_argument("--closed", action="append", default=[], help="封闭路段 ID，可重复")
    answer = p.add_mutually_exclusive_group()
    answer.add_argument(
        "-i", "--interactive", action="store_true", help="在终端确认有歧义的地名"
    )
    answer.add_argument(
        "--choose",
        action="append",
        default=[],
        metavar="ID",
        help="为有歧义的地名依次指定候选 ID，可重复（起点、终点、途经点）",
    )
    p.add_argument(
        "--server",
        default=os.getenv("LGX_ROUTE_MCP", "lgx-route-mcp"),
        help="MCP 可执行文件路径",
    )
    p.add_argument("--network", help="传给服务的自定义路网 JSON 文件")
    p.add_argument("--model", help="明确启用兼容 Chat Completions 的模型及其工具调用")
    p.add_argument("--output", type=Path, help="把调用记录写入新文件")
    p.add_argument(
        "--trace", action="store_true", help="在标准错误流逐行列出已完成的 MCP 调用，含查询地名"
    )
    output = p.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="只向标准输出写 JSON")
    output.add_argument(
        "--map-link", action="store_true", help="只输出栖川地图链接，不打开或上传"
    )
    return p


def prompt_place(label: str, places: tuple[Place, ...], *, english: bool = False) -> str:
    """Keep ordinary answers and JSON on stdout, and prompts on stderr."""
    if english:
        role, _, name = label.partition("「")
        part = {"起点": "start", "终点": "destination", "途经点": "stop"}.get(role, "place")
        term = name.removesuffix("」")
        if term == "公园":
            term = "park"
        print(f"Which “{term}” is your {part}?", file=sys.stderr)
    else:
        print(f"{label}对应多个地点。", file=sys.stderr)
    for i, place in enumerate(places, 1):
        print(f"  {i}. {place_label(place, english=english)} ({place.id})", file=sys.stderr)
    for _ in range(3):
        prompt = (
            "Choose a number or ID. Enter cancels. "
            if english
            else "请选择序号或 ID，回车取消。 "
        )
        print(prompt, file=sys.stderr, end="", flush=True)
        value = sys.stdin.readline().strip()
        if not value:
            raise PlanningError("Walk canceled." if english else "已取消路线规划。")
        for i, place in enumerate(places, 1):
            if value == str(i):
                return place.id
        if any(p.id == value for p in places):
            return value
        print(
            "Choose a listed number or ID." if english else "请输入列表中的序号或 ID。",
            file=sys.stderr,
        )
    raise PlanningError(
        "No valid choice. Walk canceled." if english else "未选中有效地点，已停止规划。"
    )


async def execute(args: argparse.Namespace) -> Trace:
    if args.map_link and args.network is not None:
        raise PlanningError("不能为自定义路网生成公开地图链接。")
    if args.query and (args.origin or args.destination or args.via):
        raise PlanningError("自然语言输入不能与 --from、--to、--via 混用。")
    if args.model and not args.query:
        raise PlanningError("--model 需要自然语言输入。")
    if args.model and (args.interactive or args.choose):
        raise PlanningError("交互选择和 --choose 仅适用于离线模式。")
    if not args.query and not (args.origin and args.destination):
        raise PlanningError("请提供一句路线请求，或同时使用 --from 和 --to。")
    answers = list(args.choose)

    def preselected(label: str, _: tuple[Place, ...]) -> str:
        if not answers:
            raise PlanningError(f"{label}也需要用 --choose 指定候选 ID。")
        return str(answers.pop(0))

    def interactive(label: str, places: tuple[Place, ...]) -> str:
        return prompt_place(label, places, english=args.lang == "en")

    choose = interactive if args.interactive else preselected if answers else None
    async with connect(args.server, args.network) as tools:
        agent = Agent(tools, choose)
        if args.model:
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
                return await plan_with_model(
                    agent,
                    args.query,
                    args.model,
                    args.closed,
                    args.step_free,
                    client,
                    qichuan=args.network is None,
                )
        intent = (
            parse_trip(args.query, qichuan=args.network is None)
            if args.query
            else Intent(origin=args.origin, destination=args.destination, via=args.via)
        )
        intent.step_free = intent.step_free or args.step_free
        result = await agent.compare(intent, args.closed)
        if answers:
            raise PlanningError("存在多余的 --choose，请只为有歧义的地点传入候选 ID。")
        return result


def trace_lines(trace: Trace, *, english: bool = False) -> list[str]:
    """Show the recorded tool calls without changing or repeating them."""
    lines: list[str] = []
    for step, event in enumerate(trace.events, 1):
        if isinstance(event, SearchEvent):
            title = event.arguments.query
            matches = event.result.places
            values = [place_label(p, english=english) for p in matches[:3]]
            if len(matches) > len(values):
                values.append(f"… (+{len(matches) - len(values)})")
            result = (", " if english else "、").join(values)
            if not result:
                result = "no match" if english else "未匹配"
        else:
            free = event.arguments.step_free
            title = (
                ("step-free" if free else "shortest")
                if english
                else ("避开台阶" if free else "最短路线")
            )
            route = event.result
            if not route.found:
                result = "unreachable" if english else "不可达"
            elif english:
                unit = "step" if route.stairs == 1 else "steps"
                result = f"{route.meters:,} m · {route.stairs} {unit}"
            else:
                result = f"{route.meters:,} 米 · {route.stairs} 级台阶"
        # 自定义路网中的控制字符不能向终端插入额外的调用行。
        line = f"{step:>2}  {event.name:<13}  {title} → {result}"
        lines.append("".join(c if c.isprintable() else " " for c in line))
    return lines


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
        english = args.lang == "en"
        if args.map_link:
            output = map_link(result, english=english)
        elif args.json:
            output = data
        else:
            output = describe(result, english=english)
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\n") as file:
                file.write(data + "\n")
        if args.trace:
            print("\n".join(trace_lines(result, english=english)), file=sys.stderr)
        print(output)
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
