# VRPTW Solver (PLIM / PuLP + CBC)

Solver exato para o **Problema de Roteamento de Veículos com Janelas de Tempo** (*Vehicle Routing Problem with Time Windows* — VRPTW), implementado em Python com **Programação Linear Inteira Mista (PLIM)** usando a biblioteca [PuLP](https://github.com/coin-or/pulp) e o solver CBC.

O projeto implementa a formulação de **fluxo em arcos de três índices** (`VRPTW1`), conforme apresentada em **Toth & Vigo (2014)**, com Big-M apertado por arco e restrição explícita de retorno ao depósito dentro da janela de fechamento.

---

## Visão geral

O solver:

- lê uma instância VRPTW em JSON;
- monta e resolve o modelo PLIM exato (CBC);
- extrai as rotas e a cronologia de atendimento;
- valida a solução de forma **independente** (sem PuLP);
- gera visualizações (mapa de rotas e diagrama de Gantt);
- exibe um relatório detalhado no terminal.

## Estrutura do projeto

```text
vrptw-solver/
├── pyproject.toml
├── README.md
├── .gitignore
├── data/
│   └── default_instance.json      # Instância padrão (5 clientes, 2 veículos)
├── outputs/                       # Figuras geradas (ignorado no git, exceto .gitkeep opcional)
├── src/
│   └── vrptw/
│       ├── __init__.py
│       ├── models.py              # Modelos de dados (Node, Instance, Route, Solution)
│       ├── solver.py              # Formulação PLIM (PuLP/CBC)
│       ├── validator.py           # Validador independente de factibilidade
│       ├── visualizer.py          # Mapa 2D + Gantt temporal (matplotlib)
│       └── cli.py                 # Interface de linha de comando (argparse + rich)
└── tests/
    ├── __init__.py
    └── test_vrptw.py              # Suíte pytest
```

## Formulação matemática (resumo)

### Conjuntos
- $V = \{0, 1, \dots, n\}$: nós (0 = depósito)
- $N = \{1, \dots, n\}$: clientes
- $K = \{1, \dots, |K|\}$: veículos homogêneos com capacidade $Q$

### Parâmetros
- $c_{ij} = t_{ij}$: distância/tempo de viagem euclidiano, arredondado para 2 casas decimais
- $q_i$: demanda do cliente $i$
- $[a_i, b_i]$: janela de tempo do nó $i$
- $s_i$: tempo de serviço do nó $i$

### Variáveis
- $x_{ijk} \in \{0,1\}$: 1 se o veículo $k$ percorre o arco $(i,j)$
- $T_{ik} \ge 0$: início do atendimento do nó $i$ pelo veículo $k$
- $T^{ret}_k \ge 0$: instante de retorno do veículo $k$ ao depósito

### Objetivo
Minimizar o custo total de deslocamento:

$$
\min Z = \sum_{k \in K} \sum_{i \in V} \sum_{j \in V, j \neq i} c_{ij} x_{ijk}
$$

Opcionalmente (`minimize_wait=True`, padrão), adiciona-se um termo lexicográfico infinitesimal ($\epsilon = 10^{-6}$) sobre $\sum T_{ik} + \sum T^{ret}_k$ para eliminar degenerescência temporal (evita atrasos artificiais quando há folga), **sem alterar** o valor ótimo $Z^*$ reportado.

### Restrições
1. **Visita única:** $\sum_{k \in K} \sum_{j \in V, j \neq i} x_{ijk} = 1, \forall i \in N$
2. **Conservação de fluxo:** $\sum_{i \in V, i \neq j} x_{ijk} - \sum_{l \in V, l \neq j} x_{jlk} = 0, \forall j \in N, \forall k \in K$
3. **Saída do depósito (≤ 1):** $\sum_{j \in N} x_{0jk} \le 1, \forall k \in K$
4. **Retorno ao depósito:** $\sum_{i \in N} x_{i0k} = \sum_{j \in N} x_{0jk}, \forall k \in K$
5. **Capacidade:** $\sum_{i \in N} q_i \sum_{j \in V, j \neq i} x_{ijk} \le Q, \forall k \in K$
6. **Janelas de tempo:** $a_i \le T_{ik} \le b_i, \forall i \in V, \forall k \in K$; $T^{ret}_k \le b_0$
7. **Sincronização temporal (MTZ, Big-M apertado):**
   - $M_{ij} = \max(0, b_i + s_i + t_{ij} - a_j)$
   - $T_{ik} + s_i + t_{ij} - T_{jk} \le M_{ij}(1 - x_{ijk}), \forall i \in V, \forall j \in N, j \neq i, \forall k \in K$
8. **Retorno ao depósito antes do fechamento:**
   - $M_{i0} = \max(0, b_i + s_i + t_{i0} - a_0)$
   - $T_{ik} + s_i + t_{i0} - T^{ret}_k \le M_{i0}(1 - x_{i0k}), \forall i \in N, \forall k \in K$
   - $T^{ret}_k \le b_0, \forall k \in K$

## Requisitos

- Python >= 3.10
- Dependências: `pulp`, `matplotlib`, `rich`, `pytest` (dev)

## Instalação

```bash
# Na pasta do projeto
python -m venv .venv
source .venv/bin/activate  # Linux/macOS
# .venv\Scripts\activate   # Windows

pip install -e ".[dev]"
```

> Observação: o PuLP instala o solver CBC (`PULP_CBC_CMD`) por padrão na maioria dos ambientes.

## Uso (CLI)

Resolver a instância padrão e gerar visualizações:

```bash
python -m vrptw.cli solve data/default_instance.json --plot
```

Opções úteis:

```bash
python -m vrptw.cli solve data/default_instance.json --plot --output-dir outputs
python -m vrptw.cli solve data/default_instance.json --no-wait-opt   # desativa desempate temporal
python -m vrptw.cli solve data/default_instance.json --msg            # mostra log do CBC
python -m vrptw.cli solve data/default_instance.json --time-limit 60  # limite de tempo (s)
```

Também é possível usar o entry point (após instalação):

```bash
vrptw solve data/default_instance.json --plot
```

## Instância padrão

Arquivo: `data/default_instance.json`

- Frota: 2 veículos idênticos, capacidade $Q = 40$
- Depósito: $(0,0)$, janela $[0, 140]$
- 5 clientes:

| Nó | Nome      | Coord. (x,y) | Demanda | Janela [a,b] | Serviço |
|----|-----------|---------------|---------|--------------|---------|
| 0  | Depósito  | (0, 0)        | 0       | [0, 140]     | 0       |
| 1  | Cliente 1 | (10, 10)      | 10      | [10, 35]     | 5       |
| 2  | Cliente 2 | (20, 10)      | 12      | [25, 60]     | 5       |
| 3  | Cliente 3 | (25, 25)      | 15      | [50, 90]     | 5       |
| 4  | Cliente 4 | (-10, 15)     | 10      | [10, 40]     | 5       |
| 5  | Cliente 5 | (-20, 20)     | 14      | [40, 80]     | 5       |

### Resultado ótimo esperado

- $Z^* = 132.80$
- Rota Leste: `0 -> 1 -> 2 -> 3 -> 0` (carga `37/40`, custo `75.31`)
- Rota Oeste: `0 -> 4 -> 5 -> 0` (carga `24/40`, custo `57.49`)

## Visualizações

Com `--plot`, o solver gera em `outputs/`:

- `routes_map.png`: mapa 2D com depósito, clientes (ID/demanda/janela) e arcos direcionados por veículo.
- `schedule_gantt.png`: Gantt por veículo com deslocamento, espera passiva, atendimento e marcadores de janelas.

## Validação independente

O módulo `vrptw.validator` verifica a solução **sem depender do PuLP**:

- visita única de cada cliente;
- rotas iniciam e terminam no depósito;
- capacidade respeitada;
- consistência temporal (chegada, espera, início de serviço dentro da janela, saída, retorno);
- retorno ao depósito dentro de $[a_0, b_0]$;
- distância total recalculada e comparada ao objetivo.

## Testes

Executar a suíte completa:

```bash
pytest -v
```

Os testes cobrem:

1. **Instância padrão**: `Z* == 132.80` (tol. `1e-2`), rotas corretas e validação independente.
2. **Fechamento do depósito**: `b_0 = 100` torna o problema inviável (`Infeasible`).
3. **Capacidade**: `Q = 30` com demanda total 61 inviabiliza (`Infeasible`).
4. **Janela impossível**: janela inalcançável a partir do depósito (`Infeasible`).
5. **Consistência temporal** (`minimize_wait=True`): cliente 2 inicia em `29.14`; cliente 5 inicia em `40.00`; `Z*` permanece `132.80`.

## Formato da instância (JSON)

```json
{
  "name": "nome_da_instancia",
  "vehicles": 2,
  "capacity": 40,
  "nodes": [
    {
      "id": 0,
      "name": "Deposito",
      "x": 0,
      "y": 0,
      "demand": 0,
      "ready_time": 0,
      "due_time": 140,
      "service_time": 0,
      "is_depot": true
    }
  ]
}
```

Campos por nó: `id`, `name`, `x`, `y`, `demand`, `ready_time` ($a_i$), `due_time` ($b_i$), `service_time` ($s_i$), `is_depot`.

## Referência

- Toth, P., & Vigo, D. (Eds.). (2014). *Vehicle Routing: Problems, Methods, and Applications* (2nd ed.). MOS-SIAM Series on Optimization. (Formulação VRPTW1 / arc-flow de três índices).

## Licença

MIT (ajuste conforme necessário).
