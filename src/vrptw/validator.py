"""Validador independente de soluções do VRPTW.

Este módulo NÃO depende do PuLP. Ele verifica factibilidade de uma solução
a partir da instância e da rota reportada, recalculando tempos e distâncias.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .models import Instance, Route, Solution


@dataclass
class ValidationResult:
    """Resultado da validação independente."""

    is_valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    recomputed_distance: float = 0.0
    checked_routes: int = 0
    checked_customers: int = 0

    def summary(self) -> str:
        status = "VALIDA" if self.is_valid else "INVALIDA"
        lines = [
            f"Validação: {status}",
            f"Rotas verificadas: {self.checked_routes}",
            f"Clientes verificados: {self.checked_customers}",
            f"Distância recalculada: {self.recomputed_distance:.2f}",
        ]
        if self.errors:
            lines.append("Erros:")
            lines.extend(f"  - {e}" for e in self.errors)
        if self.warnings:
            lines.append("Avisos:")
            lines.extend(f"  - {w}" for w in self.warnings)
        return "\n".join(lines)


def _is_close(a: float, b: float, tol: float = 1e-4) -> bool:
    return abs(a - b) <= tol


def validate_solution(
    instance: Instance,
    solution: Solution,
    *,
    tol: float = 1e-4,
    distance_tol: float = 1e-2,
) -> ValidationResult:
    """Valida uma solução do VRPTW de forma independente.

    Verificações:
    - cada cliente visitado exatamente uma vez;
    - rotas começam e terminam no depósito;
    - sem clientes repetidos/estranhos;
    - capacidade respeitada;
    - janelas de tempo respeitadas (chegada, espera, início, saída);
    - retorno ao depósito <= b_0;
    - distância recalculada consistente com o objetivo.

    Args:
        instance: Instância do problema.
        solution: Solução a validar.
        tol: Tolerância numérica para tempos.
        distance_tol: Tolerância para comparação de distância.

    Returns:
        ValidationResult com detalhes.
    """
    errors: list[str] = []
    warnings: list[str] = []

    if solution.status not in {"Optimal", "Feasible"}:
        errors.append(f"Status da solução não é viável/ótimo: {solution.status}.")
        return ValidationResult(False, errors=errors, warnings=warnings)

    customer_ids = set(instance.customer_ids)
    visited: list[int] = []
    recomputed_total = 0.0
    checked_routes = 0

    for route in solution.routes:
        seq = route.node_sequence
        if len(seq) < 2:
            errors.append(f"Veículo {route.vehicle_id}: rota malformada (sequência curta).")
            continue

        # Ignora veículos não usados representados como [0,0] ou [0]
        if seq == [0, 0] or seq == [0]:
            # veículo não usado: deve ter distância/carga zero
            if abs(route.distance) > distance_tol:
                errors.append(
                    f"Veículo {route.vehicle_id}: rota não usada mas distância={route.distance}."
                )
            if abs(route.load) > distance_tol:
                errors.append(
                    f"Veículo {route.vehicle_id}: rota não usada mas carga={route.load}."
                )
            continue

        checked_routes += 1

        if seq[0] != 0:
            errors.append(f"Veículo {route.vehicle_id}: rota não começa no depósito (início={seq[0]}).")
        if seq[-1] != 0:
            errors.append(f"Veículo {route.vehicle_id}: rota não termina no depósito (fim={seq[-1]}).")

        # Verifica nós
        for node_id in seq[1:-1]:
            if node_id not in customer_ids:
                errors.append(
                    f"Veículo {route.vehicle_id}: nó inválido na rota: {node_id}."
                )
            visited.append(node_id)

        # Capacidade e distância
        route_load = 0.0
        route_distance = 0.0
        for idx in range(len(seq) - 1):
            i, j = seq[idx], seq[idx + 1]
            try:
                route_distance += instance.distance(i, j)
            except Exception as exc:
                errors.append(f"Veículo {route.vehicle_id}: arco inválido ({i},{j}): {exc}.")
                continue
            if j != 0:
                try:
                    route_load += instance.node(j).demand
                except Exception as exc:
                    errors.append(f"Veículo {route.vehicle_id}: nó desconhecido {j}: {exc}.")

        route_distance = round(route_distance, 2)
        recomputed_total += route_distance

        if route_load > instance.capacity + tol:
            errors.append(
                f"Veículo {route.vehicle_id}: capacidade violada ({route_load} > {instance.capacity})."
            )

        # Compara carga reportada
        if not _is_close(route_load, route.load, tol=1e-2):
            errors.append(
                f"Veículo {route.vehicle_id}: carga reportada {route.load} difere da recalculada {route_load}."
            )

        # Compara distância reportada
        if not _is_close(route_distance, route.distance, tol=distance_tol):
            errors.append(
                f"Veículo {route.vehicle_id}: distância reportada {route.distance} difere da recalculada {route_distance}."
            )

        # Validação temporal por replay.
        # Inferimos a partida do depósito a partir da primeira parada reportada,
        # para suportar soluções onde T_0k > 0 (quando minimize_wait=False).
        depot_departure = 0.0
        first_customer_stops = [s for s in route.stops if s.node_id != 0]
        if first_customer_stops:
            first = first_customer_stops[0]
            inferred = first.arrival_time - instance.distance(0, first.node_id)
            # Usa o valor inferido se for plausível (>=0)
            if inferred >= -tol:
                depot_departure = max(0.0, inferred)
        prev_departure = depot_departure

        # Replay baseado na sequência
        for idx in range(1, len(seq)):
            i = seq[idx - 1]
            j = seq[idx]
            travel = instance.distance(i, j)
            arrival = prev_departure + travel
            node_j = instance.node(j)

            if j == 0:
                # Retorno ao depósito
                if arrival > node_j.b + tol:
                    errors.append(
                        f"Veículo {route.vehicle_id}: retorno ao depósito atrasado "
                        f"({arrival:.4f} > {node_j.b:.4f})."
                    )
                # Compara com return_time reportado
                if not _is_close(arrival, route.return_time, tol=max(tol, 1e-2)):
                    # Pode haver diferença se o modelo escolheu partir mais tarde do depósito.
                    # Não é erro fatal se ainda respeita janela; registra aviso.
                    warnings.append(
                        f"Veículo {route.vehicle_id}: retorno recalculado {arrival:.4f} difere do reportado {route.return_time:.4f} "
                        f"(pode indicar partida tardia do depósito; verifique T_0k)."
                    )
                # Verifica consistência com stop de retorno, se existir
                depot_stops = [s for s in route.stops if s.node_id == 0]
                if depot_stops:
                    reported_arrival = depot_stops[-1].arrival_time
                    if not _is_close(arrival, reported_arrival, tol=max(tol, 1e-2)):
                        warnings.append(
                            f"Veículo {route.vehicle_id}: chegada de retorno recalculada {arrival:.4f} "
                            f"difere da parada reportada {reported_arrival:.4f}."
                        )
                prev_departure = arrival
                continue

            wait = max(0.0, node_j.a - arrival)
            service_start = arrival + wait
            if service_start < node_j.a - tol:
                errors.append(
                    f"Veículo {route.vehicle_id}, nó {j}: início de serviço {service_start:.4f} antes da janela {node_j.a:.4f}."
                )
            if service_start > node_j.b + tol:
                errors.append(
                    f"Veículo {route.vehicle_id}, nó {j}: início de serviço {service_start:.4f} após janela {node_j.b:.4f}."
                )
            departure = service_start + node_j.s

            # Compara com stops reportados
            matching = [s for s in route.stops if s.node_id == j]
            if not matching:
                errors.append(f"Veículo {route.vehicle_id}: parada do nó {j} ausente no relatório.")
            else:
                st = matching[0]
                # O modelo pode escolher partir mais tarde do depósito (T_0k > 0),
                # então o replay puro a partir de 0 pode divergir do T_ik reportado.
                # Verificamos consistência interna do stop reportado.
                if st.arrival_time + tol < 0:
                    errors.append(f"Veículo {route.vehicle_id}, nó {j}: chegada negativa.")
                if st.wait_time < -tol:
                    errors.append(f"Veículo {route.vehicle_id}, nó {j}: espera negativa.")
                if not _is_close(st.wait_time, max(0.0, st.window_start - st.arrival_time), tol=max(tol, 1e-2)):
                    errors.append(
                        f"Veículo {route.vehicle_id}, nó {j}: espera reportada {st.wait_time:.4f} inconsistente "
                        f"com chegada/janela ({st.arrival_time:.4f}, {st.window_start:.4f})."
                    )
                expected_start = st.arrival_time + st.wait_time
                if not _is_close(st.service_start, expected_start, tol=max(tol, 1e-2)):
                    errors.append(
                        f"Veículo {route.vehicle_id}, nó {j}: início de serviço {st.service_start:.4f} "
                        f"inconsistente com chegada+espera {expected_start:.4f}."
                    )
                if not _is_close(st.departure_time, st.service_start + st.service_time, tol=max(tol, 1e-2)):
                    errors.append(
                        f"Veículo {route.vehicle_id}, nó {j}: saída {st.departure_time:.4f} "
                        f"inconsistente com início+serviço {(st.service_start + st.service_time):.4f}."
                    )
                if st.service_start < st.window_start - tol or st.service_start > st.window_end + tol:
                    errors.append(
                        f"Veículo {route.vehicle_id}, nó {j}: início reportado {st.service_start:.4f} fora da janela "
                        f"[{st.window_start:.4f}, {st.window_end:.4f}]."
                    )

            prev_departure = departure

    # Verifica unicidade de visitas
    visited_set = set(visited)
    missing = customer_ids - visited_set
    duplicates = sorted([c for c in visited_set if visited.count(c) > 1])

    for c in sorted(missing):
        errors.append(f"Cliente {c} não foi visitado.")
    for c in duplicates:
        errors.append(f"Cliente {c} foi visitado mais de uma vez ({visited.count(c)}x).")

    if len(visited) != len(customer_ids):
        # já coberto por missing/duplicates, mas deixa explícito
        pass

    # Compara distância total
    recomputed_total = round(recomputed_total, 2)
    if not _is_close(recomputed_total, solution.objective, tol=distance_tol):
        errors.append(
            f"Objetivo reportado {solution.objective:.2f} difere da distância recalculada {recomputed_total:.2f}."
        )

    return ValidationResult(
        is_valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        recomputed_distance=recomputed_total,
        checked_routes=checked_routes,
        checked_customers=len(visited_set),
    )
