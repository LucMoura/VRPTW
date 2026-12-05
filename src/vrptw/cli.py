"""Interface de linha de comando (CLI) para o solver VRPTW."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .models import Instance, Solution
from .solver import solve_vrptw
from .validator import validate_solution
from .visualizer import generate_all_plots


console = Console()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vrptw",
        description="Solver exato para VRPTW (PLIM 3 índices / PuLP+CBC).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    solve_parser = subparsers.add_parser(
        "solve",
        help="Resolve uma instância VRPTW a partir de arquivo JSON.",
    )
    solve_parser.add_argument(
        "instance",
        type=str,
        help="Caminho para a instância JSON.",
    )
    solve_parser.add_argument(
        "--plot",
        action="store_true",
        help="Gera visualizações (mapa de rotas e Gantt) em outputs/.",
    )
    solve_parser.add_argument(
        "--output-dir",
        type=str,
        default="outputs",
        help="Diretório para salvar visualizações (padrão: outputs).",
    )
    solve_parser.add_argument(
        "--no-wait-opt",
        action="store_true",
        help="Desativa o desempate temporal (minimize_wait=False).",
    )
    solve_parser.add_argument(
        "--time-limit",
        type=float,
        default=None,
        help="Limite de tempo do solver em segundos.",
    )
    solve_parser.add_argument(
        "--msg",
        action="store_true",
        help="Exibe logs do solver CBC.",
    )
    solve_parser.add_argument(
        "--tol",
        type=float,
        default=1e-4,
        help="Tolerância numérica para validação.",
    )

    return parser


def _status_style(status: str) -> str:
    if status == "Optimal":
        return "bold green"
    if status in {"Feasible"}:
        return "bold yellow"
    return "bold red"


def _print_header(instance: Instance) -> None:
    console.print(
        Panel.fit(
            f"[bold]VRPTW Solver[/bold]\n"
            f"Instância: [cyan]{instance.name}[/cyan]\n"
            f"Nós: {len(instance.nodes)} (1 depósito + {len(instance.customers)} clientes) | "
            f"Veículos: {instance.vehicles} | Capacidade: {instance.capacity:g}",
            border_style="blue",
        )
    )


def _print_solution_summary(solution: Solution, instance: Instance) -> None:
    status_text = Text(solution.status, style=_status_style(solution.status))
    table = Table(title="Resumo da Solução", box=box.SIMPLE_HEAVY)
    table.add_column("Campo", style="bold")
    table.add_column("Valor")
    table.add_row("Status", status_text)
    table.add_row("Ótimo", "Sim" if solution.is_optimal else "Não")
    table.add_row("Solver", solution.solver_name)
    table.add_row("Tempo de resolução (s)", f"{solution.solve_time_seconds:.4f}")
    table.add_row("Objetivo Z* (distância)", f"{solution.objective:.2f}")
    table.add_row("Veículos usados", f"{solution.used_vehicles}/{instance.vehicles}")
    table.add_row("Distância total (recalc.)", f"{solution.total_distance:.2f}")
    table.add_row("Minimizar espera (desempate)", "Sim" if solution.minimize_wait else "Não")
    console.print(table)


def _print_routes(solution: Solution) -> None:
    table = Table(title="Resumo das Rotas", box=box.ROUNDED, show_lines=True)
    table.add_column("Veículo", justify="center", style="bold")
    table.add_column("Sequência")
    table.add_column("Carga", justify="right")
    table.add_column("Distância", justify="right")
    table.add_column("Retorno (t)", justify="right")

    for route in solution.routes:
        seq = " -> ".join(str(n) for n in route.node_sequence)
        used = " (não usado)" if not route.is_used else ""
        table.add_row(
            f"V{route.vehicle_id}{used}",
            seq,
            f"{route.load:g}",
            f"{route.distance:.2f}",
            f"{route.return_time:.2f}",
        )
    console.print(table)


def _print_chronological_table(solution: Solution) -> None:
    table = Table(
        title="Tabela Cronológica Detalhada",
        box=box.ROUNDED,
        show_lines=False,
        header_style="bold cyan",
    )
    table.add_column("Veículo", justify="center")
    table.add_column("Nó", justify="center")
    table.add_column("Nome")
    table.add_column("Chegada", justify="right")
    table.add_column("Espera", justify="right")
    table.add_column("Início serviço", justify="right")
    table.add_column("Serviço", justify="right")
    table.add_column("Saída", justify="right")
    table.add_column("Janela [a,b]", justify="center")
    table.add_column("Carga acum.", justify="right")
    table.add_column("Status", justify="center")

    for route in solution.used_routes:
        # Linha de partida do depósito
        depot_departure = 0.0
        customer_stops = [s for s in route.stops if s.node_id != 0]
        if customer_stops:
            first = customer_stops[0]
            # inferir partida
            # distância do depósito ao primeiro
            # (não temos instance aqui; mas podemos inferir pela chegada - travel não está direto)
            # usamos 0.0 como base; a tabela de paradas já mostra a chegada real.
            depot_departure = 0.0
        table.add_row(
            f"V{route.vehicle_id}",
            "0",
            "Depósito (saída)",
            "-",
            "-",
            f"{depot_departure:.2f}",
            "0.00",
            f"{depot_departure:.2f}",
            "-",
            "0",
            "[green]OK[/green]",
        )

        for stop in route.stops:
            window = f"[{stop.window_start:g}, {stop.window_end:g}]"
            ok = stop.is_on_time
            # retorno ao depósito: também verificar janela
            if stop.node_id == 0:
                ok = stop.arrival_time <= stop.window_end + 1e-6
            status = "[green]OK[/green]" if ok else "[red]VIOLAÇÃO[/red]"
            table.add_row(
                f"V{route.vehicle_id}",
                str(stop.node_id),
                stop.node_name,
                f"{stop.arrival_time:.2f}",
                f"{stop.wait_time:.2f}",
                f"{stop.service_start:.2f}",
                f"{stop.service_time:.2f}",
                f"{stop.departure_time:.2f}",
                window,
                f"{stop.cumulative_load:g}",
                status,
            )
        table.add_section()

    console.print(table)


def _print_validation(result: object) -> None:
    from .validator import ValidationResult

    assert isinstance(result, ValidationResult)
    if result.is_valid:
        console.print(Panel.fit("[bold green]Validação independente: PASSOU[/bold green]", border_style="green"))
    else:
        console.print(Panel.fit("[bold red]Validação independente: FALHOU[/bold red]", border_style="red"))
        for err in result.errors:
            console.print(f"  [red]- {err}[/red]")
    if result.warnings:
        console.print("[yellow]Avisos da validação:[/yellow]")
        for w in result.warnings:
            console.print(f"  [yellow]- {w}[/yellow]")
    console.print(f"Distância recalculada (validador): [bold]{result.recomputed_distance:.2f}[/bold]")


def cmd_solve(args: argparse.Namespace) -> int:
    instance_path = Path(args.instance)
    if not instance_path.exists():
        console.print(f"[red]Arquivo não encontrado:[/red] {instance_path}")
        return 2

    instance = Instance.from_json(instance_path)
    _print_header(instance)

    solution = solve_vrptw(
        instance,
        minimize_wait=not args.no_wait_opt,
        msg=args.msg,
        time_limit_s=args.time_limit,
    )

    _print_solution_summary(solution, instance)

    if solution.status not in {"Optimal", "Feasible"}:
        console.print(
            Panel.fit(
                f"[bold red]Solução inviável ou não encontrada.[/bold red]\nStatus: {solution.status}",
                border_style="red",
            )
        )
        return 1

    _print_routes(solution)
    _print_chronological_table(solution)

    validation = validate_solution(instance, solution, tol=args.tol)
    _print_validation(validation)

    if args.plot:
        paths = generate_all_plots(instance, solution, output_dir=args.output_dir, dpi=300)
        console.print(Panel.fit("[bold]Visualizações geradas[/bold]", border_style="magenta"))
        for name, p in paths.items():
            exists = "OK" if Path(p).exists() else "NÃO ENCONTRADO"
            console.print(f"  - {name}: [cyan]{p}[/cyan] [{ 'green' if exists=='OK' else 'red' }]{exists}[/]")

    # Confirma arquivos se plot solicitado
    if args.plot:
        expected = [Path(args.output_dir) / "routes_map.png", Path(args.output_dir) / "schedule_gantt.png"]
        missing = [p for p in expected if not p.exists()]
        if missing:
            console.print(f"[red]Arquivos esperados não encontrados: {missing}[/red]")
            return 3

    return 0 if validation.is_valid else 4


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "solve":
        return cmd_solve(args)

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
