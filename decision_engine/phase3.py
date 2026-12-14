"""Frozen backend-facing ports. Bind immutable snapshot metadata per request."""

from dataclasses import dataclass

from . import Phase2Engine
from .allocation import Constraints, Method, plan_allocations
from .interfaces import Allocation, Demand, Route, RouteRequest, Stock
from .routing import RouteOptions, plan_route


@dataclass(frozen=True)
class Phase3Engine(Phase2Engine):
    constraints: Constraints = Constraints()
    method: Method = "priority"
    route_options: RouteOptions = RouteOptions()

    def recommend_allocations(
        self, demands: tuple[Demand, ...], stock: tuple[Stock, ...]
    ) -> tuple[Allocation, ...]:
        return plan_allocations(demands, stock, method=self.method,
                                constraints=self.constraints).recommendations

    def calculate_route(self, request: RouteRequest) -> Route:
        return plan_route(request, options=self.route_options).primary.route
