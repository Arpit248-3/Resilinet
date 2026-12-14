"""In-memory flood-v1 operations. Never writes fixture files or opens a database."""

import json
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from random import Random
from uuid import UUID

from ._validation import count, ratio
from .interfaces import Road, RouteRequest
from .routing import NodeLocation, RoadInfo, RouteOptions, RouteReview, plan_route

_DATA = Path(__file__).resolve().parents[1] / "datasets"


class FloodSimulation:
    """A private synthetic branch. Every successful operation advances one simulated minute."""

    def __init__(self, seed: int = 1729):
        self._seed = seed
        self._baseline = tuple(json.loads((_DATA / name).read_text(encoding="utf-8"))
                               for name in ("flood-v1.json", "flood-v1-context.json"))
        self.reset()

    def reset(self) -> None:
        self._random = Random(self._seed)
        self._data, self._context = deepcopy(self._baseline)
        self._conditions = {UUID(r["road_id"]): datetime.fromisoformat(r["observed_at"])
                            for r in self._data["blockage_reports"]}
        self._emergencies: dict[tuple[UUID, str], datetime] = {}

    def snapshot(self) -> tuple[dict, dict]:
        """Independent copies in the original FloodScenario and context formats."""
        return deepcopy(self._data), deepcopy(self._context)

    @property
    def as_of(self) -> datetime:
        return datetime.fromisoformat(self._data["as_of"])

    def _tick(self) -> str:
        instant = self.as_of + timedelta(minutes=1)
        self._data["as_of"] = instant.isoformat().replace("+00:00", "Z")
        return self._data["as_of"]

    def request_history(self, village_id: UUID, sku: str, initial_wait: int) -> tuple[int, bool]:
        """Age baseline requests from the cutoff and new ones from first receipt."""
        count("initial wait", initial_wait)
        key = (village_id, sku)
        original = any((UUID(d["village_id"]), d["sku"]) == key for d in self._baseline[1]["demands"])
        if original:
            start = datetime.fromisoformat(self._baseline[0]["as_of"])
        elif key in self._emergencies:
            start = self._emergencies[key]
        else:
            raise ValueError("Unknown request")
        elapsed = (self.as_of - start) // timedelta(minutes=1)
        return elapsed + (initial_wait if original else 0), key in self._emergencies

    def _id(self) -> str:
        return str(UUID(int=self._random.getrandbits(128), version=4))

    def _row(self, collection: str, key: str, value: str) -> dict:
        for row in self._data[collection]:
            if row[key] == value:
                return row
        raise ValueError(f"Unknown reference in {collection}")

    def increase_severity(self, village_id: UUID, delta: float) -> None:
        increment = ratio("delta", delta)
        if not increment:
            raise ValueError("Expected a positive hazard increment")
        village = self._row("villages", "id", str(village_id))
        village["hazard_severity"] = float(min(1, ratio("hazard", village["hazard_severity"]) + increment))
        self._tick()

    def change_connectivity(self, village_id: UUID, estimate: float) -> None:
        if ratio("connectivity", estimate) is None:
            raise ValueError("Expected a connectivity estimate")
        self._row("villages", "id", str(village_id))["connectivity_estimate"] = estimate
        self._tick()

    def set_available(self, sku: str, quantity: int) -> None:
        count("available inventory", quantity)
        if quantity is None:
            raise ValueError("Expected inventory quantity")
        row = self._row("inventory", "sku", sku)
        count("on-hand inventory", quantity + row["reserved"])
        row["on_hand"] = row["reserved"] + quantity
        self._tick()

    def reduce_inventory(self, sku: str, quantity: int) -> None:
        count("inventory reduction", quantity, positive=True)
        if quantity is None:
            raise ValueError("Expected a positive reduction")
        row = self._row("inventory", "sku", sku)
        self.set_available(sku, row["on_hand"] - row["reserved"] - quantity)

    def _project_road(self, road: dict, blocked: bool, instant: str) -> None:
        road["blocked"] = blocked
        self._conditions[UUID(road["id"])] = self.as_of
        reports = self._data["blockage_reports"]
        reports[:] = [r for r in reports if r["road_id"] != road["id"]]
        if blocked:
            reports.append({"id": self._id(), "road_id": road["id"], "observed_at": instant,
                            "source": "field_team"})

    def set_road(self, road_id: UUID, *, blocked: bool) -> None:
        if type(blocked) is not bool:
            raise ValueError("Expected a boolean road status")
        road = self._row("roads", "id", str(road_id))
        self._project_road(road, blocked, self._tick())

    def disconnect(self, village_id: UUID) -> None:
        """Close every directed inbound edge, including edges outside the current route."""
        self._row("villages", "id", str(village_id))
        instant = self._tick()
        for road in self._data["roads"]:
            if road["destination_node_id"] == str(village_id) and not road["blocked"]:
                self._project_road(road, True, instant)

    def _report(self, village_id: UUID, text: str, instant: str) -> UUID:
        event_id = self._id()
        self._data["reports"].append({
            "id": event_id, "village_id": str(village_id), "text": text,
            "locale": "en-IN", "observed_at": instant, "status": "received",
        })
        silent = self._data["potential_silent_zone_ids"]
        if str(village_id) in silent:
            silent.remove(str(village_id))
        return UUID(event_id)

    def new_emergency(self, village_id: UUID, *, text: str, sku: str, quantity: int) -> UUID:
        """Add a synthetic report and explicit demand. Never infer units from the message."""
        self._row("villages", "id", str(village_id))
        self._row("inventory", "sku", sku)
        count("emergency demand", quantity, positive=True)
        if quantity is None or not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ValueError("Invalid emergency payload")
        demands = self._context["demands"]
        for row in demands:
            if row["village_id"] == str(village_id) and row["sku"] == sku:
                count("combined demand", row["quantity"] + quantity)
                row["quantity"] += quantity
                break
        else:
            demands.append({"village_id": str(village_id), "sku": sku, "quantity": quantity})
        instant = self._tick()
        self._emergencies.setdefault((village_id, sku), self.as_of)
        return self._report(village_id, text, instant)

    def add_conflicting_reports(self, village_id: UUID) -> tuple[UUID, UUID]:
        """Record both claims without resolving them or creating duplicate demand."""
        self._row("villages", "id", str(village_id))
        instant = self._tick()
        ids = []
        for supports, text in ((True, "Flood assistance needed. Please rescue us."),
                               (False, "No flood assistance needed. No rescue required.")):
            report_id = self._report(village_id, text, instant)
            ids.append(report_id)
            self._context["evidence_signals"].append({
                "id": self._id(), "village_id": str(village_id), "source": "citizen",
                "independent_source_key": f"synthetic-source-{report_id}",
                "observed_at": instant, "supports_claim": supports,
            })
        return ids[0], ids[1]

    def route_inputs(self, destination: UUID) -> tuple[RouteRequest, RouteOptions]:
        nodes = [*self._data["villages"], self._data["depot"], self._data["shelter"]]
        locations = tuple(NodeLocation(UUID(n["id"]), **n["location"]) for n in nodes)
        roads = tuple(Road(UUID(r["id"]), UUID(r["source_node_id"]), UUID(r["destination_node_id"]),
                           r["distance_m"], r["hazard_severity"], r["blocked"]) for r in self._data["roads"])
        request = RouteRequest(UUID(self._data["depot"]["id"]), destination,
                               tuple(n.node_id for n in locations), roads, self.as_of)
        info = tuple(RoadInfo(key, value) for key, value in self._conditions.items())
        return request, RouteOptions(locations, info)

    def route_to(self, destination: UUID, *, max_hazard: float | None = None) -> RouteReview:
        request, options = self.route_inputs(destination)
        return plan_route(request, options=replace(options, max_hazard=max_hazard))
