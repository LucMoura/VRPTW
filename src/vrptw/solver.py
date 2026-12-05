"""Solver PLIM para o VRPTW (formulação de 3 índices, fluxo em arcos).

Implementa a formulação VRPTW1 (Toth & Vigo, 2014) com:
- variáveis binárias de arco x_{ijk}
- variáveis contínuas de início de serviço T_{ik}
- variáveis contínuas de retorno ao depósito Tret_k
- Big-M apertado por arco para sincronização temporal
- restrição explícita de retorno ao depósito dentro de [a_0, b_0]

A função objetivo minimiza a distância total. Opcionalmente adiciona um
termo de desempate temporal (infinitesimal) para eliminar degenerescência
de horários sem alterar o custo ótimo Z*.
"""

from __future__ import annotations

import math
import time
from typing import Any

import pulp

from .models import Instance, Route, RouteStop, Solution


# Epsilon padrão para desempate temporal. Deve ser pequeno o suficiente para
# não alterar a decisão ótima de custo (distâncias são múltiplos efetivos de 0.01).
DEFAULT_EPSILON = 1e-6


def _build_distance_matrix(instance: Instance) -> dict[tuple[int, int], float]:
    """Matriz de distância/tempo de viagem c_ij = t_ij."""
    dist: dict[tuple[int, int], float] = {}
    for i in instance.nodes:
        for j in instance.nodes:
            if i.id == j.id:
                continue
            dist[(i.id, j.id)] = instance.distance(i.id, j.id)
    return dist


def _big_m(instance: Instance, i: int, j: int, dist: dict[tuple[int, int], float]) -> float:
    """Big-M apertado por arco: M_ij = max(0, b_i + s_i + t_ij - a_j)."""
    ni = instance.node(i)
    nj = instance.node(j)
    return max(0.0, ni.b + ni.s + dist[(i, j)] - nj.a)


def _extract_routes(
    instance: Instance,
    x_val: dict[tuple[int, int, int], float],
    t_val: dict[tuple[int, int], float],
    tret_val: dict[int, float],
    dist: dict[tuple[int, int], float],
) -> list[Route]:
    """Reconstrói rotas a partir dos valores das variáveis."""
    routes: list[Route] = []

    for k in instance.vehicle_ids:
        # Encontra sucessor a partir do depósito
        next_from: dict[int, int] = {}
        for i in instance.node_ids:
            for j in instance.node_ids:
                if i == j:
                    continue
                if x_val.get((i, j, k), 0.0) > 0.5:
                    next_from[i] = j

        if 0 not in next_from:
            # Veículo não utilizado
            routes.append(
                Route(
                    vehicle_id=k,
                    node_sequence=[0, 0],
                    stops=[],
                    distance=0.0,
                    load=0.0,
                    return_time=0.0,
                )
            )
            continue

        # Reconstrói sequência
        sequence = [0]
        current = 0
        visited_guard = set()
        while True:
            if current not in next_from:
                break
            nxt = next_from[current]
            sequence.append(nxt)
            if nxt == 0:
                break
            if nxt in visited_guard:
                # Proteção contra loop (não deveria ocorrer em solução viável)
                break
            visited_guard.add(nxt)
            current = nxt

        # Se não fechou no depósito, força fechamento (robustez)
        if sequence[-1] != 0:
            sequence.append(0)

        # Calcula métricas e paradas por replay temporal
        stops: list[RouteStop] = []
        total_distance = 0.0
        cumulative_load = 0.0
        prev_node = 0
        # Horário de saída do depósito: usa T[0,k] do modelo quando disponível.
        departure_prev = t_val.get((0, k), 0.0)

        for idx in range(1, len(sequence)):
            node_id = sequence[idx]
            travel = dist[(prev_node, node_id)]
            arrival = departure_prev + travel
            total_distance += travel

            node = instance.node(node_id)
            if node_id == 0:
                # Parada de retorno ao depósito.
                # Usa o instante físico de chegada (departure_prev + travel).
                # O modelo garante arrival <= Tret_k <= b_0; com minimize_wait eles coincidem.
                physical_return = arrival
                model_tret = tret_val.get(k, arrival)
                return_time = max(physical_return, model_tret) if model_tret >= physical_return - 1e-6 else physical_return
                # Para relatório, prefira o tempo físico de chegada (instante exato de retorno).
                return_time = physical_return
                stops.append(
                    RouteStop(
                        node_id=0,
                        node_name=node.name,
                        arrival_time=round(arrival, 6),
                        wait_time=round(max(0.0, return_time - arrival), 6),
                        service_start=round(return_time, 6),
                        service_time=0.0,
                        departure_time=round(return_time, 6),
                        window_start=node.a,
                        window_end=node.b,
                        demand=0.0,
                        cumulative_load=cumulative_load,
                    )
                )
                departure_prev = return_time
                break

            # Usa T_{ik} do modelo como início de serviço (fonte primária)
            service_start_model = t_val.get((node_id, k), arrival)
            # Garante consistência mínima (não antes da chegada nem da janela)
            service_start = max(arrival, node.a, service_start_model)
            # Mas preferimos o valor do modelo quando ele é consistente
            if service_start_model >= arrival - 1e-6 and service_start_model >= node.a - 1e-6:
                service_start = service_start_model

            wait = max(0.0, service_start - arrival)
            departure = service_start + node.s
            cumulative_load += node.demand

            stops.append(
                RouteStop(
                    node_id=node_id,
                    node_name=node.name,
                    arrival_time=round(arrival, 6),
                    wait_time=round(wait, 6),
                    service_start=round(service_start, 6),
                    service_time=node.s,
                    departure_time=round(departure, 6),
                    window_start=node.a,
                    window_end=node.b,
                    demand=node.demand,
                    cumulative_load=cumulative_load,
                )
            )
            prev_node = node_id
            departure_prev = departure

        route_distance = round(total_distance, 2)
        # Instante de retorno = chegada física ao depósito (última parada)
        if stops and stops[-1].node_id == 0:
            return_time_final = stops[-1].arrival_time
        else:
            return_time_final = float(tret_val.get(k, departure_prev))

        routes.append(
            Route(
                vehicle_id=k,
                node_sequence=sequence,
                stops=stops,
                distance=route_distance,
                load=cumulative_load,
                return_time=round(float(return_time_final), 6),
            )
        )

    return routes


def solve_vrptw(
    instance: Instance,
    *,
    minimize_wait: bool = True,
    msg: bool = False,
    time_limit_s: int | None = None,
    epsilon: float = DEFAULT_EPSILON,
    solver_name: str = "CBC",
) -> Solution:
    """Resolve o VRPTW por PLIM (3 índices, fluxo em arcos).

    Args:
        instance: Instância do problema.
        minimize_wait: Se True, adiciona desempate temporal infinitesimal para
            evitar atrasos artificiais (degenerescência temporal).
        msg: Se True, exibe log do solver.
        time_limit_s: Limite de tempo do solver (segundos).
        epsilon: Peso do termo de desempate temporal.
        solver_name: Nome do solver (apenas informativo no resultado).

    Returns:
        Solution com status, objetivo (distância pura), rotas e tempos.
    """
    start = time.perf_counter()

    V = instance.node_ids
    N = instance.customer_ids
    K = instance.vehicle_ids
    dist = _build_distance_matrix(instance)

    model = pulp.LpProblem("VRPTW_3Index_ArcFlow", pulp.LpMinimize)

    # --- Variáveis ---
    x: dict[tuple[int, int, int], pulp.LpVariable] = {}
    for k in K:
        for i in V:
            for j in V:
                if i == j:
                    continue
                x[(i, j, k)] = pulp.LpVariable(f"x_{i}_{j}_{k}", cat=pulp.LpBinary)

    T: dict[tuple[int, int], pulp.LpVariable] = {}
    for k in K:
        for i in V:
            node = instance.node(i)
            T[(i, k)] = pulp.LpVariable(
                f"T_{i}_{k}",
                lowBound=node.a,
                upBound=node.b,
                cat=pulp.LpContinuous,
            )

    Tret: dict[int, pulp.LpVariable] = {}
    depot = instance.depot
    for k in K:
        Tret[k] = pulp.LpVariable(
            f"Tret_{k}",
            lowBound=0.0,
            upBound=depot.b,
            cat=pulp.LpContinuous,
        )

    # Variável auxiliar de uso do veículo (facilita linking)
    y: dict[int, pulp.LpAffineExpression] = {
        k: pulp.lpSum(x[(0, j, k)] for j in N) for k in K
    }

    # --- Função objetivo ---
    distance_cost = pulp.lpSum(
        dist[(i, j)] * x[(i, j, k)] for k in K for i in V for j in V if i != j
    )

    if minimize_wait:
        # Desempate lexicográfico infinitesimal: não altera Z* de distância.
        temporal_tiebreak = pulp.lpSum(T[(i, k)] for i in V for k in K) + pulp.lpSum(
            Tret[k] for k in K
        )
        model += distance_cost + epsilon * temporal_tiebreak, "Objective_MinDistance_MinWait"
    else:
        model += distance_cost, "Objective_MinDistance"

    # --- Restrições ---

    # (1) Visita única a cada cliente
    for i in N:
        model += (
            pulp.lpSum(x[(i, j, k)] for k in K for j in V if j != i) == 1,
            f"VisitOnce_{i}",
        )

    # (2) Conservação de fluxo nos clientes
    for j in N:
        for k in K:
            model += (
                pulp.lpSum(x[(i, j, k)] for i in V if i != j)
                - pulp.lpSum(x[(j, l, k)] for l in V if l != j)
                == 0,
                f"FlowCons_{j}_{k}",
            )

    # (3) Saída do depósito (no máximo uma vez por veículo)
    for k in K:
        model += (
            pulp.lpSum(x[(0, j, k)] for j in N) <= 1,
            f"DepotOut_{k}",
        )

    # (4) Retorno obrigatório ao depósito
    for k in K:
        model += (
            pulp.lpSum(x[(i, 0, k)] for i in N) == y[k],
            f"DepotReturn_{k}",
        )

    # (5) Capacidade da frota
    for k in K:
        model += (
            pulp.lpSum(instance.node(i).q * pulp.lpSum(x[(i, j, k)] for j in V if j != i) for i in N)
            <= instance.capacity,
            f"Capacity_{k}",
        )

    # (6) Janelas de tempo rígidas já aplicadas via bounds de T e Tret.
    # Reforço explícito (redundante, mas documenta a formulação):
    for k in K:
        model += (Tret[k] <= depot.b, f"DepotClose_{k}")

    # (7) Sincronização temporal entre nós (MTZ) com Big-M apertado por arco
    for k in K:
        for i in V:
            for j in N:
                if i == j:
                    continue
                m_ij = _big_m(instance, i, j, dist)
                model += (
                    T[(i, k)] + instance.node(i).s + dist[(i, j)] - T[(j, k)]
                    <= m_ij * (1 - x[(i, j, k)]),
                    f"TimeSync_{i}_{j}_{k}",
                )

    # (8) Retorno explícito ao depósito antes do fechamento
    for k in K:
        for i in N:
            m_i0 = _big_m(instance, i, 0, dist)
            model += (
                T[(i, k)] + instance.node(i).s + dist[(i, 0)] - Tret[k]
                <= m_i0 * (1 - x[(i, 0, k)]),
                f"ReturnTime_{i}_{k}",
            )

    # Restrições de fortalecimento: vincula tempos ao uso do veículo.
    # Evita que variáveis de veículos não usados recebam valores arbitrários
    # (dentro da janela) que poderiam poluir o termo de desempate temporal.
    for k in K:
        model += (T[(0, k)] <= depot.b * y[k], f"LinkDepotStart_{k}")
        model += (Tret[k] <= depot.b * y[k], f"LinkReturnUse_{k}")
        for i in N:
            node_i = instance.node(i)
            visits_i_k = pulp.lpSum(x[(i, j, k)] for j in V if j != i)
            # Se não visitado pelo veículo k, fixa T[i,k] em a_i (limite inferior).
            model += (
                T[(i, k)] <= node_i.a + (node_i.b - node_i.a) * visits_i_k,
                f"LinkVisit_{i}_{k}",
            )
            model += (
                T[(i, k)] >= node_i.a,
                f"LB_T_{i}_{k}",
            )

    # --- Solve ---
    solver = pulp.PULP_CBC_CMD(msg=1 if msg else 0, timeLimit=time_limit_s)
    model.solve(solver)

    elapsed = time.perf_counter() - start
    status = pulp.LpStatus.get(model.status, str(model.status))
    is_optimal = status == "Optimal"

    # Extrai solução
    if model.status not in (pulp.constants.LpStatusOptimal, pulp.constants.LpStatusNotSolved):
        # Infeasible, Unbounded, etc.
        return Solution(
            status=status,
            objective=float("nan"),
            routes=[],
            solve_time_seconds=elapsed,
            solver_name=solver_name,
            is_optimal=False,
            minimize_wait=minimize_wait,
        )

    # Se NotSolved mas com solução viável (timeout), tenta extrair
    if model.status == pulp.constants.LpStatusNotSolved:
        try:
            _ = pulp.value(distance_cost)
            if _ is None:
                return Solution(
                    status=status,
                    objective=float("nan"),
                    routes=[],
                    solve_time_seconds=elapsed,
                    solver_name=solver_name,
                    is_optimal=False,
                    minimize_wait=minimize_wait,
                )
        except Exception:
            return Solution(
                status=status,
                objective=float("nan"),
                routes=[],
                solve_time_seconds=elapsed,
                solver_name=solver_name,
                is_optimal=False,
                minimize_wait=minimize_wait,
            )

    x_val: dict[tuple[int, int, int], float] = {}
    for key, var in x.items():
        val = var.value()
        x_val[key] = float(val) if val is not None else 0.0

    t_val: dict[tuple[int, int], float] = {}
    for key, var in T.items():
        val = var.value()
        t_val[key] = float(val) if val is not None else 0.0

    tret_val: dict[int, float] = {}
    for k, var in Tret.items():
        val = var.value()
        tret_val[k] = float(val) if val is not None else 0.0

    routes = _extract_routes(instance, x_val, t_val, tret_val, dist)

    # Objetivo reportado = distância pura (sem epsilon)
    pure_distance = round(sum(r.distance for r in routes), 2)

    return Solution(
        status=status,
        objective=pure_distance,
        routes=routes,
        solve_time_seconds=elapsed,
        solver_name=solver_name,
        is_optimal=is_optimal,
        minimize_wait=minimize_wait,
    )
