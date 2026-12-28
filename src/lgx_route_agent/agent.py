"""Resolve ambiguous names, compare both policies, then verify before reporting."""

import re
from collections.abc import Callable
from urllib.parse import urlencode

from .transport import PlanningError, Tools
from .types import (
    Intent,
    Lookup,
    Matches,
    Place,
    Request,
    Route,
    RouteEvent,
    Routes,
    SearchEvent,
    Trace,
)

STEP_FREE = re.compile(
    r"(?:避开|避让|不要走|不要|不走|不爬|不经|不经过|无|没有)(?:楼梯|台阶)|无障碍|轮椅|婴儿车|step[- ]free",
    re.IGNORECASE,
)
TRIP = re.compile(
    r"(?:从|from\s+)?\s*(?P<origin>.+?)\s*(?:到|去|→|->|\s+to\s+)\s*(?P<destination>.+)",
    re.IGNORECASE,
)


def question_name(name: str, *, qichuan: bool) -> str:
    """Normalize spoken names only. An explicit ID of 'park' means River Park."""
    if not qichuan:
        return name.strip()
    value = re.sub(r"^the\s+", "", name.strip(), flags=re.IGNORECASE)
    return "公园" if value.casefold() == "park" else value


def parse_trip(text: str, *, qichuan: bool = True) -> Intent:
    parts = [s.strip() for s in re.split(r"[,，。；;]", text.strip()) if s.strip()]
    match = TRIP.fullmatch(parts[0]) if parts else None
    if not match:
        raise PlanningError(
            "请按「从南站到美术馆，途经花园，避开台阶」输入，或指定 --from 和 --to。"
        )
    via = None
    free = False
    for part in parts[1:]:
        if STEP_FREE.fullmatch(part):
            free = True
        elif (
            waypoint := re.fullmatch(r"(?:途经|经过|经由|via\s+)\s*(.+)", part, re.IGNORECASE)
        ) and via is None:
            via = waypoint[1]
        else:
            raise PlanningError(f"无法确认「{part}」的含义。请把途经点和避开台阶用逗号分隔。")
    return Intent(
        origin=question_name(match["origin"], qichuan=qichuan),
        destination=question_name(match["destination"], qichuan=qichuan),
        via=question_name(via, qichuan=qichuan) if via else None,
        step_free=free,
    )


ChoosePlace = Callable[[str, tuple[Place, ...]], str]


class Agent:
    """One request per instance. Successful lookups are cached within the run only."""

    def __init__(self, tools: Tools, choose: ChoosePlace | None = None) -> None:
        self.tools = tools
        self.choose = choose
        self.lookups: list[SearchEvent] = []
        self.cache: dict[str, Matches] = {}

    async def lookup(self, query: str) -> Matches:
        args = Lookup(query=query)
        if args.query in self.cache:
            return self.cache[args.query]
        # The shared trace format allows fourteen events, including two plans.
        if len(self.lookups) >= 12:
            raise PlanningError("地名查找已达上限，请简化路线。")
        raw = await self.tools.call("search_places", args.model_dump())
        result = Matches.model_validate(raw)
        if self.lookups and self.lookups[0].result.network != result.network:
            raise PlanningError("查找过程中路网已变化，请重新规划。")
        self.lookups.append(SearchEvent(arguments=args, result=result))
        self.cache[args.query] = result
        if len(result.places) == 1:
            self.cache[result.places[0].id] = result
        return result

    async def resolve(self, query: str, role: str = "地点") -> str:
        matches = await self.lookup(query)
        if not matches.places:
            raise PlanningError(f"没找到「{query}」，请检查地名或输入地点 ID。")
        if len(matches.places) != 1:
            if self.choose is not None:
                chosen = self.choose(f"{role}「{query}」", tuple(matches.places))
                candidate = next((p for p in matches.places if p.id == chosen), None)
                if candidate is None:
                    raise PlanningError(f"「{chosen}」不在{role}「{query}」的候选地点中。")
                # Resolve the chosen ID again. Keep the original ambiguous search
                # in the trace, and never let a callback inject an arbitrary ID.
                confirmed = await self.lookup(chosen)
                if confirmed.places != [candidate]:
                    raise PlanningError(f"{role}候选地点已变化，请重新选择。")
                return candidate.id
            candidates = "、".join(f"{p.name} ({p.id})" for p in matches.places[:6])
            raise PlanningError(f"「{query}」对应多个地点，请选择 {candidates}。")
        return matches.places[0].id

    async def compare(self, intent: Intent, closed: list[str]) -> Trace:
        req = Request(
            origin=await self.resolve(intent.origin, "起点"),
            destination=await self.resolve(intent.destination, "终点"),
            via=await self.resolve(intent.via, "途经点") if intent.via else None,
            closed=sorted(set(closed)),
            step_free=intent.step_free,
        )
        network = self.lookups[0].result.network
        events: list[SearchEvent | RouteEvent] = list(self.lookups)
        routes: list[Route] = []
        for free in (False, True):
            args = req.model_copy(update={"step_free": free})
            raw = await self.tools.call(
                "plan_route", args.model_dump(by_alias=True, exclude_none=True)
            )
            result = Route.model_validate(raw)
            result.verify(args, network)
            routes.append(result)
            events.append(RouteEvent(arguments=args, result=result))
        return Trace(
            network=network,
            request=req,
            routes=Routes(shortest=routes[0], step_free=routes[1]),
            events=events,
        )


def map_link(trace: Trace, *, english: bool = False) -> str:
    """Encode only resolved IDs and constraints. Never upload or open a link."""
    if trace.network != "qichuan-v1":
        raise PlanningError("只有栖川示例路网可以生成地图链接。")
    q = trace.request
    args = [
        ("from", q.origin),
        ("to", q.destination),
        ("mode", "free" if q.step_free else "short"),
    ]
    if q.via:
        args.append(("via", q.via))
    args.extend(("closed", edge) for edge in sorted(q.closed))
    lang = "?lang=en" if english else ""
    return f"https://github-qixi.github.io/lgx-route-studio/{lang}#{urlencode(args)}"


def place_label(place: Place, *, english: bool) -> str:
    if english:
        for alias in place.aliases:
            if re.fullmatch(r"[a-zA-Z ]+", alias):
                return alias.title()
    return place.name


def describe(trace: Trace, *, english: bool = False) -> str:
    selected = trace.selected
    places = {
        p.id: place_label(p, english=english)
        for e in trace.events
        if isinstance(e, SearchEvent)
        for p in e.result.places
    }
    start, end = places[trace.request.origin], places[trace.request.destination]
    waypoint = trace.request.via
    title = f"{start} → {places[waypoint]} → {end}" if waypoint else f"{start} → {end}"
    if english:
        if not selected.found:
            if trace.routes.shortest.found:
                return f"{title}. Every route uses stairs."
            return f"{title}. No route with the current stop and closures."
        unit = "step" if selected.stairs == 1 else "steps"
        summary = f"{title}. {selected.meters:,} m, {selected.stairs} {unit}."
        if not trace.routes.step_free.found:
            return summary + " No step-free route is available."
        short = trace.routes.shortest
        extra = trace.routes.step_free.meters - short.meters
        if not extra:
            return summary + " The shortest route is already step-free."
        unit = "step" if short.stairs == 1 else "steps"
        return summary + f" Avoiding {short.stairs} {unit} adds {extra:,} m."
    if not selected.found:
        if trace.routes.shortest.found:
            return f"{title} 没有符合条件的无台阶路线。其余可达路线都有台阶。"
        return f"{title} 在当前封路和途经条件下不可达。"
    result = f"{title}，{selected.meters:,} 米，{selected.stairs} 级台阶。"
    if not trace.routes.step_free.found:
        return result + "当前没有无台阶路线。"
    extra = trace.routes.step_free.meters - trace.routes.shortest.meters
    if not extra:
        return result + "最短路线已避开台阶。"
    return result + f"避开 {trace.routes.shortest.stairs} 级台阶需多走 {extra:,} 米。"
