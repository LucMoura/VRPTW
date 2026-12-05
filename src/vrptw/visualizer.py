"""Visualizações para soluções do VRPTW.

Gera:
- Mapa 2D das rotas (routes_map.png)
- Diagrama de Gantt temporal (schedule_gantt.png)
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import matplotlib

matplotlib.use("Agg")  # Backend não-interativo (robusto em servidores/CI)
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

from .models import Instance, Solution


# Paleta de cores (acessível e distinta)
ROUTE_COLORS = [
    "#1f77b4",  # azul
    "#d62728",  # vermelho
    "#2ca02c",  # verde
    "#9467bd",  # roxo
    "#ff7f0e",  # laranja
    "#17becf",  # ciano
    "#8c564b",  # marrom
    "#e377c2",  # rosa
]


def _color_for_vehicle(vehicle_id: int) -> str:
    return ROUTE_COLORS[(vehicle_id - 1) % len(ROUTE_COLORS)]


def _ensure_output_dir(path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def plot_routes(
    instance: Instance,
    solution: Solution,
    out_path: str | Path = "outputs/routes_map.png",
    *,
    dpi: int = 300,
    show: bool = False,
) -> Path:
    """Plota o mapa 2D das rotas.

    Args:
        instance: Instância do problema.
        solution: Solução a visualizar.
        out_path: Caminho do arquivo de saída.
        dpi: Resolução da imagem.
        show: Se True, exibe a figura (além de salvar).

    Returns:
        Caminho do arquivo salvo.
    """
    out_path = _ensure_output_dir(out_path)
    fig, ax = plt.subplots(figsize=(10, 8))

    # Desenha rotas (arcos direcionados)
    for route in solution.used_routes:
        color = _color_for_vehicle(route.vehicle_id)
        seq = route.node_sequence
        for idx in range(len(seq) - 1):
            i = instance.node(seq[idx])
            j = instance.node(seq[idx + 1])
            dx = j.x - i.x
            dy = j.y - i.y
            ax.annotate(
                "",
                xy=(j.x, j.y),
                xytext=(i.x, i.y),
                arrowprops=dict(
                    arrowstyle="-|>",
                    color=color,
                    lw=2.0,
                    mutation_scale=14,
                    shrinkA=10,
                    shrinkB=10,
                    alpha=0.9,
                ),
            )
            # Rótulo de sequência próximo ao ponto médio
            mx = i.x + 0.55 * dx
            my = i.y + 0.55 * dy
            ax.text(
                mx,
                my,
                f"V{route.vehicle_id}",
                fontsize=7,
                color=color,
                alpha=0.8,
                ha="center",
                va="center",
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.6),
            )

    # Desenha nós
    depot = instance.depot
    ax.scatter(
        [depot.x],
        [depot.y],
        marker="s",
        s=180,
        c="#000000",
        zorder=5,
        label="Depósito",
    )
    ax.annotate(
        f"Depósito (0)\n[{depot.a:.0f}, {depot.b:.0f}]",
        (depot.x, depot.y),
        textcoords="offset points",
        xytext=(8, 8),
        fontsize=9,
        fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.2", fc="#fff8dc", ec="#666666", alpha=0.9),
    )

    for node in instance.customers:
        ax.scatter([node.x], [node.y], marker="o", s=90, c="#444444", zorder=5)
        ax.annotate(
            f"{node.id}: {node.name}\nq={node.demand:g}  [{node.a:g}, {node.b:g}]",
            (node.x, node.y),
            textcoords="offset points",
            xytext=(8, -4),
            fontsize=8,
            bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="#aaaaaa", alpha=0.85),
        )

    # Legenda de rotas
    legend_handles = [
        Patch(facecolor=_color_for_vehicle(r.vehicle_id), edgecolor="none", label=f"Veículo {r.vehicle_id} (carga={r.load:g}, dist={r.distance:.2f})")
        for r in solution.used_routes
    ]
    legend_handles.insert(0, Patch(facecolor="#000000", edgecolor="none", label="Depósito"))
    ax.legend(handles=legend_handles, loc="best", fontsize=8, framealpha=0.9)

    ax.set_title(
        f"VRPTW - Mapa de Rotas\nZ* = {solution.objective:.2f} | Veículos usados: {solution.used_vehicles}/{instance.vehicles}",
        fontsize=12,
        fontweight="bold",
    )
    ax.set_xlabel("X")
    ax.set_ylabel("Y")
    ax.grid(True, linestyle="--", alpha=0.35)

    # Margem visual
    xs = [n.x for n in instance.nodes]
    ys = [n.y for n in instance.nodes]
    pad_x = max(10.0, (max(xs) - min(xs)) * 0.2)
    pad_y = max(10.0, (max(ys) - min(ys)) * 0.2)
    ax.set_xlim(min(xs) - pad_x, max(xs) + pad_x)
    ax.set_ylim(min(ys) - pad_y, max(ys) + pad_y)
    ax.set_aspect("equal", adjustable="box")

    fig.tight_layout()
    fig.savefig(out_path, dpi=dpi, bbox_inches="tight")
    if show:
        plt.show()
    plt.close(fig)
    return out_path


def plot_gantt(
    instance: Instance,
    solution: Solution,
    out_path: str | Path = "outputs/schedule_gantt.png",
    *,
    dpi: int = 300,
    show: bool = False,
) -> Path:
    """Plota o diagrama de Gantt temporal das rotas.

    Mostra por veículo: deslocamento, espera passiva, atendimento e janelas.
    """
    out_path = _ensure_output_dir(out_path)

    used_routes = solution.used_routes
    if not used_routes:
        used_routes = solution.routes[:1]

    fig_height = max(4.0, 1.8 * len(used_routes) + 2.0)
    fig, ax = plt.subplots(figsize=(13, fig_height))

    y_ticks: list[float] = []
    y_labels: list[str] = []
    bar_height = 0.45

    for row, route in enumerate(used_routes):
        y = float(len(used_routes) - 1 - row)
        y_ticks.append(y)
        y_labels.append(f"Veículo {route.vehicle_id}")
        color = _color_for_vehicle(route.vehicle_id)

        seq = route.node_sequence
        # Partida do depósito
        depot_departure = 0.0
        customer_stops = [s for s in route.stops if s.node_id != 0]
        if customer_stops:
            first = customer_stops[0]
            depot_departure = max(0.0, first.arrival_time - instance.distance(0, first.node_id))

        prev_departure = depot_departure
        prev_node = 0

        for stop in [s for s in route.stops if s.node_id != 0]:
            node = instance.node(stop.node_id)
            travel = instance.distance(prev_node, stop.node_id)
            travel_start = prev_departure
            travel_end = travel_start + travel

            # Deslocamento
            ax.barh(
                y,
                travel_end - travel_start,
                left=travel_start,
                height=bar_height,
                color="#bdbdbd",
                edgecolor="#666666",
                alpha=0.7,
                hatch="///",
            )

            # Espera
            if stop.wait_time > 1e-6:
                ax.barh(
                    y,
                    stop.wait_time,
                    left=stop.arrival_time,
                    height=bar_height,
                    color="#fdd835",
                    edgecolor="#666666",
                    alpha=0.8,
                )

            # Atendimento
            ax.barh(
                y,
                stop.service_time,
                left=stop.service_start,
                height=bar_height,
                color=color,
                edgecolor="#333333",
                alpha=0.9,
            )

            # Janela do cliente [a_i, b_i]
            ax.plot(
                [node.a, node.b],
                [y + bar_height / 2 + 0.08, y + bar_height / 2 + 0.08],
                color=color,
                linewidth=1.5,
                alpha=0.5,
            )
            ax.plot([node.a, node.a], [y + bar_height / 2 + 0.03, y + bar_height / 2 + 0.13], color=color, linewidth=1.5, alpha=0.5)
            ax.plot([node.b, node.b], [y + bar_height / 2 + 0.03, y + bar_height / 2 + 0.13], color=color, linewidth=1.5, alpha=0.5)

            # Rótulo do cliente
            ax.text(
                stop.service_start + stop.service_time / 2,
                y,
                f"C{stop.node_id}",
                ha="center",
                va="center",
                fontsize=8,
                color="white",
                fontweight="bold",
            )

            prev_departure = stop.departure_time
            prev_node = stop.node_id

        # Retorno ao depósito
        return_stop = [s for s in route.stops if s.node_id == 0]
        if return_stop:
            ret = return_stop[-1]
            travel = instance.distance(prev_node, 0)
            travel_start = prev_departure
            travel_end = travel_start + travel
            ax.barh(
                y,
                travel_end - travel_start,
                left=travel_start,
                height=bar_height,
                color="#bdbdbd",
                edgecolor="#666666",
                alpha=0.7,
                hatch="///",
            )
            ax.text(
                ret.arrival_time,
                y - bar_height / 2 - 0.12,
                f"ret={ret.arrival_time:.2f}",
                ha="center",
                va="top",
                fontsize=7,
                color="#333333",
            )

    # Linha de fechamento do depósito
    b0 = instance.depot.b
    ax.axvline(b0, color="#d62728", linestyle="--", linewidth=1.5, alpha=0.8, label=f"Fechamento depósito (b0={b0:g})")
    ax.axvline(0, color="#333333", linestyle=":", linewidth=1.0, alpha=0.5)

    ax.set_yticks(y_ticks)
    ax.set_yticklabels(y_labels)
    ax.set_xlabel("Tempo")
    ax.set_title(
        f"VRPTW - Diagrama de Gantt (Z* = {solution.objective:.2f})",
        fontsize=12,
        fontweight="bold",
    )
    ax.grid(True, axis="x", linestyle="--", alpha=0.35)

    legend_handles = [
        Patch(facecolor="#bdbdbd", edgecolor="#666666", hatch="///", label="Deslocamento"),
        Patch(facecolor="#fdd835", edgecolor="#666666", label="Espera passiva"),
        Patch(facecolor="#4c72b0", edgecolor="#333333", label="Atendimento (serviço)"),
        Patch(facecolor="none", edgecolor="#d62728", linestyle="--", label=f"Fechamento depósito (b0={b0:g})"),
    ]
    ax.legend(handles=legend_handles, loc="upper right", fontsize=8, framealpha=0.9)

    # Limites do eixo X
    max_time = max([instance.depot.b] + [r.return_time for r in used_routes] + [1.0])
    ax.set_xlim(-2, max_time * 1.08)

    fig.tight_layout()
    fig.savefig(out_path, dpi=dpi, bbox_inches="tight")
    if show:
        plt.show()
    plt.close(fig)
    return out_path


def generate_all_plots(
    instance: Instance,
    solution: Solution,
    output_dir: str | Path = "outputs",
    *,
    dpi: int = 300,
) -> dict[str, Path]:
    """Gera todas as visualizações padrão.

    Returns:
        Dicionário com nomes e caminhos dos arquivos gerados.
    """
    output_dir = Path(output_dir)
    routes_path = plot_routes(instance, solution, output_dir / "routes_map.png", dpi=dpi)
    gantt_path = plot_gantt(instance, solution, output_dir / "schedule_gantt.png", dpi=dpi)
    return {"routes_map": routes_path, "schedule_gantt": gantt_path}
