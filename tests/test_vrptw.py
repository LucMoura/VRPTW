"""Testes automatizados para o solver VRPTW.

Cobre:
- solução ótima da instância padrão
- inviabilidade por fechamento do depósito
- inviabilidade por capacidade
- inviabilidade por janela de tempo impossível
- consistência temporal com minimize_wait=True
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from vrptw.models import Instance
from vrptw.solver import solve_vrptw
from vrptw.validator import validate_solution


DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DEFAULT_INSTANCE_PATH = DATA_DIR / "default_instance.json"


@pytest.fixture(scope="session")
def default_instance() -> Instance:
    """Carrega a instância padrão."""
    assert DEFAULT_INSTANCE_PATH.exists(), f"Instância padrão não encontrada: {DEFAULT_INSTANCE_PATH}"
    return Instance.from_json(DEFAULT_INSTANCE_PATH)


def _route_by_sequence(solution, sequence):
    """Encontra rota por sequência exata."""
    for route in solution.routes:
        if route.node_sequence == sequence:
            return route
    return None


def _find_route_starting_with(solution, first_customer_id):
    """Encontra rota que começa com depósito -> cliente informado."""
    for route in solution.routes:
        seq = route.node_sequence
        if len(seq) >= 3 and seq[0] == 0 and seq[1] == first_customer_id:
            return route
    return None


def _get_stop(route, node_id):
    for stop in route.stops:
        if stop.node_id == node_id:
            return stop
    return None


class TestDefaultInstance:
    def test_default_instance_optimal(self, default_instance: Instance) -> None:
        """Instância padrão: Z*=132.80, rotas corretas e validação independente OK."""
        solution = solve_vrptw(default_instance, minimize_wait=True, msg=False)

        assert solution.status == "Optimal"
        assert solution.is_optimal is True
        assert solution.objective == pytest.approx(132.80, abs=1e-2)

        # Validação independente
        validation = validate_solution(default_instance, solution)
        assert validation.is_valid, validation.summary()
        assert validation.recomputed_distance == pytest.approx(132.80, abs=1e-2)

        # Rotas corretas (independente de qual veículo recebeu qual rota)
        east = _route_by_sequence(solution, [0, 1, 2, 3, 0])
        west = _route_by_sequence(solution, [0, 4, 5, 0])

        assert east is not None, f"Rota leste [0,1,2,3,0] não encontrada. Rotas: {[r.node_sequence for r in solution.routes]}"
        assert west is not None, f"Rota oeste [0,4,5,0] não encontrada. Rotas: {[r.node_sequence for r in solution.routes]}"

        assert east.load == pytest.approx(37, abs=1e-6)
        assert east.distance == pytest.approx(75.31, abs=1e-2)

        assert west.load == pytest.approx(24, abs=1e-6)
        assert west.distance == pytest.approx(57.49, abs=1e-2)

        # Todos os clientes visitados
        all_customers = {c for r in solution.routes for c in r.customers_served}
        assert all_customers == {1, 2, 3, 4, 5}
        assert solution.used_vehicles == 2


class TestInfeasibility:
    def test_depot_deadline_infeasible(self, default_instance: Instance) -> None:
        """Reduz b_0 para valor impossível de retorno -> Infeasible.

        O cliente 3 tem janela [50,90] e serviço 5, e a viagem 3->0 custa 35.36.
        Portanto o retorno mais cedo possível ao depósito após atender o cliente 3 é
        50 + 5 + 35.36 = 90.36, o que torna b_0=80 inviável.
        """
        data = default_instance.to_dict()
        # Deposito é o nó 0
        for node in data["nodes"]:
            if node["id"] == 0:
                node["due_time"] = 80
        instance = Instance.from_dict(data)

        solution = solve_vrptw(instance, minimize_wait=True, msg=False)

        assert solution.status == "Infeasible"

    def test_capacity_infeasible(self, default_instance: Instance) -> None:
        """Reduz Q para 30 (demanda total 61, 2 veículos) -> Infeasible."""
        data = default_instance.to_dict()
        data["capacity"] = 30
        instance = Instance.from_dict(data)

        # Sanidade: demanda total excede capacidade total da frota
        assert instance.total_demand == 61
        assert instance.vehicles * instance.capacity == 60

        solution = solve_vrptw(instance, minimize_wait=True, msg=False)

        assert solution.status == "Infeasible"

    def test_impossible_time_window_infeasible(self, default_instance: Instance) -> None:
        """Janela inalcançável a partir do depósito -> Infeasible."""
        data = default_instance.to_dict()
        # Cliente 1: distância do depósito = 14.14, então janela [0, 5] é impossível.
        for node in data["nodes"]:
            if node["id"] == 1:
                node["ready_time"] = 0
                node["due_time"] = 5
        instance = Instance.from_dict(data)

        # Confirma que é mesmo impossível (tempo de viagem > due_time)
        assert instance.travel_time(0, 1) > 5

        solution = solve_vrptw(instance, minimize_wait=True, msg=False)

        assert solution.status == "Infeasible"


class TestTemporalConsistency:
    def test_temporal_consistency_minimize_wait(self, default_instance: Instance) -> None:
        """Com minimize_wait=True, horários devem ser os mais cedo possíveis sem alterar Z*."""
        solution = solve_vrptw(default_instance, minimize_wait=True, msg=False)

        assert solution.status == "Optimal"
        assert solution.objective == pytest.approx(132.80, abs=1e-2)

        validation = validate_solution(default_instance, solution)
        assert validation.is_valid, validation.summary()

        # Rota leste: 0 -> 1 -> 2 -> 3 -> 0
        east = _route_by_sequence(solution, [0, 1, 2, 3, 0])
        assert east is not None, f"Rota leste não encontrada. Rotas: {[r.node_sequence for r in solution.routes]}"

        stop2 = _get_stop(east, 2)
        assert stop2 is not None, "Parada do cliente 2 não encontrada na rota leste."
        # Cliente 2: chegada = 14.14 (0->1) + 5 (serviço 1) + 10.00 (1->2) = 29.14
        # Janela [25,60], então início deve ser 29.14 (sem espera desnecessária)
        assert stop2.arrival_time == pytest.approx(29.14, abs=0.05)
        assert stop2.service_start == pytest.approx(29.14, abs=0.05)
        assert stop2.wait_time == pytest.approx(0.0, abs=0.05)

        # Rota oeste: 0 -> 4 -> 5 -> 0
        west = _route_by_sequence(solution, [0, 4, 5, 0])
        assert west is not None, f"Rota oeste não encontrada. Rotas: {[r.node_sequence for r in solution.routes]}"

        stop5 = _get_stop(west, 5)
        assert stop5 is not None, "Parada do cliente 5 não encontrada na rota oeste."
        # Cliente 5: chegada = 18.03 (0->4) + 5 (serviço 4) + 11.18 (4->5) = 34.21
        # Janela [40,80], então início deve ser exatamente na abertura: 40.00
        assert stop5.arrival_time == pytest.approx(34.21, abs=0.05)
        assert stop5.service_start == pytest.approx(40.00, abs=0.05)
        assert stop5.wait_time == pytest.approx(5.79, abs=0.1)
