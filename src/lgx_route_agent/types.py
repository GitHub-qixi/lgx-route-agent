"""Wire types shared with the Go planner and the TypeScript replay UI."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=96)]
Distance = Annotated[int, Field(ge=0)]


class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=True)


class Intent(Wire):
    origin: Name
    destination: Name
    via: Name | None = None
    step_free: bool = Field(False, alias="stepFree")


class Place(Wire):
    id: Identifier
    name: Name
    x: int
    y: int
    aliases: list[str] = Field(default_factory=list)


class Matches(Wire):
    network: Identifier
    places: list[Place]


class Request(Wire):
    origin: Identifier = Field(alias="from")
    destination: Identifier = Field(alias="to")
    via: Identifier | None = None
    step_free: bool = Field(alias="stepFree")
    closed: list[Identifier] = Field(default_factory=list, max_length=64)


class Route(Wire):
    network: Identifier
    found: bool
    meters: Distance
    stairs: Distance
    stops: list[Identifier]
    segments: list[Identifier]

    @model_validator(mode="after")
    def check_shape(self) -> Self:
        if not self.found:
            if self.stops or self.segments or self.meters or self.stairs:
                raise ValueError("unreachable route must be empty")
        elif len(self.stops) != len(self.segments) + 1 or bool(self.segments) != bool(
            self.meters
        ):
            raise ValueError("inconsistent route geometry or distance")
        elif not self.segments and self.stairs:
            raise ValueError("zero-length route cannot have stairs")
        return self

    def verify(self, request: Request, network: str) -> None:
        if self.network != network:
            raise ValueError("network changed during planning")
        if not self.found:
            return
        if self.stops[0] != request.origin or self.stops[-1] != request.destination:
            raise ValueError("unexpected endpoints")
        if request.via and request.via not in self.stops:
            raise ValueError("missing waypoint")
        if request.step_free and self.stairs:
            raise ValueError("planner returned stairs despite a step-free request")
        if set(request.closed).intersection(self.segments):
            raise ValueError("planner used a closed segment")


class Lookup(Wire):
    query: Name


class SearchEvent(Wire):
    name: Literal["search_places"] = "search_places"
    arguments: Lookup
    result: Matches


class RouteEvent(Wire):
    name: Literal["plan_route"] = "plan_route"
    arguments: Request
    result: Route


class Routes(Wire):
    shortest: Route
    step_free: Route = Field(alias="stepFree")


class Trace(Wire):
    schema_version: Literal[1] = Field(1, alias="schemaVersion")
    source: Literal["mcp"] = "mcp"
    network: Identifier
    request: Request
    routes: Routes
    events: list[SearchEvent | RouteEvent] = Field(min_length=3, max_length=14)

    @property
    def selected(self) -> Route:
        return self.routes.step_free if self.request.step_free else self.routes.shortest

    @model_validator(mode="after")
    def check_trace(self) -> Self:
        short, free = self.routes.shortest, self.routes.step_free
        if free.found and (not short.found or free.meters < short.meters):
            raise ValueError("constrained route cannot beat the shortest path")
        if short.found and not short.stairs and (not free.found or free.meters != short.meters):
            raise ValueError("a step-free shortest route is already available")
        plans: list[RouteEvent] = []
        resolved: set[str] = set()
        for event in self.events:
            if isinstance(event, SearchEvent):
                if plans or event.result.network != self.network:
                    raise ValueError("out-of-order lookup or changed network")
                if len(event.result.places) == 1:
                    resolved.add(event.result.places[0].id)
            else:
                plans.append(event)
        if any(
            p and p not in resolved
            for p in (self.request.origin, self.request.destination, self.request.via)
        ):
            raise ValueError("unresolved place")
        if len(plans) != 2:
            raise ValueError("expected exactly two planning calls")
        for event, free_mode, route in zip(plans, [False, True], [short, free], strict=True):
            expected = self.request.model_copy(update={"step_free": free_mode})
            if event.arguments != expected or event.result != route:
                raise ValueError("trace does not match planner calls")
            route.verify(expected, self.network)
        return self
