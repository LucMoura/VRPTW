"""Modelos de dados para o VRPTW.

Este módulo define as estruturas tipadas usadas em toda a aplicação:
- Node: nó (depósito ou cliente)
- Instance: instância completa do problema
- RouteStop/Route/Solution: resultado do solver
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def euclidean_distance(x1: float, y1: float, x2: float, y2: float) -> float:
    """Distância euclidiana arredondada para 2 casas decimais.

    A mesma função é usada como custo (c_ij) e tempo de viagem (t_ij),
    conforme especificação do projeto.
    """
    return round(math.hypot(x1 - x2, y1 - y2), 2)


@dataclass(frozen=True)
class Node:
    """Nó da rede (depósito ou cliente)."""

    id: int
    name: str
    x: float
    y: float
    demand: float
    ready_time: float  # a_i
    due_time: float  # b_i
    service_time: float  # s_i
    is_depot: bool = False

    def __post_init__(self) -> None:
        if self.demand < 0:
            raise ValueError(f"Nó {self.id}: demanda não pode ser negativa.")
        if self.ready_time < 0:
            raise ValueError(f"Nó {self.id}: ready_time não pode ser negativo.")
        if self.due_time < self.ready_time:
            raise ValueError(
                f"Nó {self.id}: due_time ({self.due_time}) < ready_time ({self.ready_time})."
            )
        if self.service_time < 0:
            raise ValueError(f"Nó {self.id}: service_time não pode ser negativo.")

    @property
    def a(self) -> float:
        """Início da janela de tempo (alias)."""
        return self.ready_time

    @property
    def b(self) -> float:
        """Fim da janela de tempo (alias)."""
        return self.due_time

    @property
    def q(self) -> float:
        """Demanda (alias)."""
        return self.demand

    @property
    def s(self) -> float:
        """Tempo de serviço (alias)."""
        return self.service_time


@dataclass
class Instance:
    """Instância do VRPTW."""

    name: str
    vehicles: int
    capacity: float
    nodes: list[Node]
    _distance_cache: dict[tuple[int, int], float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if self.vehicles <= 0:
            raise ValueError("O número de veículos deve ser positivo.")
        if self.capacity <= 0:
            raise ValueError("A capacidade deve ser positiva.")
        ids = [n.id for n in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("IDs de nós duplicados na instância.")
        depots = [n for n in self.nodes if n.is_depot or n.id == 0]
        if len(depots) != 1:
            raise ValueError("A instância deve conter exatamente 1 depósito (id=0).")
        if depots[0].id != 0:
            raise ValueError("O depósito deve ter id=0.")
        # Preenche cache de distâncias
        for i in self.nodes:
            for j in self.nodes:
                if i.id != j.id:
                    self._distance_cache[(i.id, j.id)] = euclidean_distance(
                        i.x, i.y, j.x, j.y
                    )

    @property
    def depot(self) -> Node:
        """Retorna o nó depósito."""
        for node in self.nodes:
            if node.id == 0:
                return node
        raise ValueError("Depósito não encontrado.")

    @property
    def customers(self) -> list[Node]:
        """Retorna apenas os clientes (exclui depósito)."""
        return [n for n in self.nodes if n.id != 0]

    @property
    def node_ids(self) -> list[int]:
        """IDs de todos os nós (inclui depósito)."""
        return [n.id for n in self.nodes]

    @property
    def customer_ids(self) -> list[int]:
        """IDs dos clientes."""
        return [n.id for n in self.customers]

    @property
    def vehicle_ids(self) -> list[int]:
        """IDs dos veículos (1-indexado)."""
        return list(range(1, self.vehicles + 1))

    def node(self, node_id: int) -> Node:
        """Obtém um nó pelo ID."""
        for n in self.nodes:
            if n.id == node_id:
                return n
        raise KeyError(f"Nó {node_id} não encontrado.")

    def distance(self, i: int, j: int) -> float:
        """Distância/tempo de viagem c_ij = t_ij entre dois nós."""
        if i == j:
            return 0.0
        return self._distance_cache[(i, j)]

    def travel_time(self, i: int, j: int) -> float:
        """Tempo de viagem t_ij (igual à distância neste modelo)."""
        return self.distance(i, j)

    @property
    def total_demand(self) -> float:
        """Demanda total dos clientes."""
        return sum(n.demand for n in self.customers)

    def to_dict(self) -> dict[str, Any]:
        """Serializa a instância para dicionário."""
        return {
            "name": self.name,
            "vehicles": self.vehicles,
            "capacity": self.capacity,
            "nodes": [
                {
                    "id": n.id,
                    "name": n.name,
                    "x": n.x,
                    "y": n.y,
                    "demand": n.demand,
                    "ready_time": n.ready_time,
                    "due_time": n.due_time,
                    "service_time": n.service_time,
                    "is_depot": n.is_depot,
                }
                for n in self.nodes
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Instance":
        """Cria uma instância a partir de um dicionário."""
        nodes = [
            Node(
                id=int(n["id"]),
                name=str(n.get("name", f"No {n['id']}")),
                x=float(n["x"]),
                y=float(n["y"]),
                demand=float(n.get("demand", 0)),
                ready_time=float(n["ready_time"]),
                due_time=float(n["due_time"]),
                service_time=float(n.get("service_time", 0)),
                is_depot=bool(n.get("is_depot", int(n["id"]) == 0)),
            )
            for n in data["nodes"]
        ]
        return cls(
            name=str(data.get("name", "instance")),
            vehicles=int(data["vehicles"]),
            capacity=float(data["capacity"]),
            nodes=nodes,
        )

    @classmethod
    def from_json(cls, path: str | Path) -> "Instance":
        """Carrega uma instância a partir de arquivo JSON."""
        path = Path(path)
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return cls.from_dict(data)

    def save_json(self, path: str | Path) -> None:
        """Salva a instância em arquivo JSON."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2, ensure_ascii=False)
            f.write("\n")


@dataclass
class RouteStop:
    """Registro cronológico de uma parada em uma rota."""

    node_id: int
    node_name: str
    arrival_time: float
    wait_time: float
    service_start: float
    service_time: float
    departure_time: float
    window_start: float
    window_end: float
    demand: float
    cumulative_load: float

    @property
    def is_on_time(self) -> bool:
        """Verifica se o início do serviço respeita a janela."""
        eps = 1e-6
        return (self.window_start - eps) <= self.service_start <= (self.window_end + eps)


@dataclass
class Route:
    """Rota de um veículo."""

    vehicle_id: int
    node_sequence: list[int]
    stops: list[RouteStop]
    distance: float
    load: float
    return_time: float

    @property
    def is_used(self) -> bool:
        """Indica se o veículo atende ao menos um cliente."""
        return len(self.node_sequence) > 2

    @property
    def customers_served(self) -> list[int]:
        """IDs dos clientes atendidos (sem depósito)."""
        return [n for n in self.node_sequence if n != 0]


@dataclass
class Solution:
    """Solução do VRPTW."""

    status: str
    objective: float
    routes: list[Route]
    solve_time_seconds: float
    solver_name: str = "CBC"
    is_optimal: bool = False
    minimize_wait: bool = True

    @property
    def total_distance(self) -> float:
        """Distância total (soma das rotas)."""
        return sum(r.distance for r in self.routes)

    @property
    def used_vehicles(self) -> int:
        """Número de veículos utilizados."""
        return sum(1 for r in self.routes if r.is_used)

    @property
    def used_routes(self) -> list[Route]:
        """Rotas efetivamente utilizadas."""
        return [r for r in self.routes if r.is_used]

    def route_of_customer(self, customer_id: int) -> Route | None:
        """Retorna a rota que atende o cliente, se houver."""
        for route in self.routes:
            if customer_id in route.customers_served:
                return route
        return None
