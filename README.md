# EVE Trade Suite

Suite de três aplicações Python para análise de mercado e trading no EVE Online.

---

## Aplicações

### `eve_trade.py` — Trade Finder (aplicação principal)
Interface principal com 29 abas. Por padrão aparecem 21 (o núcleo de uso diário); as demais ficam em grupos opcionais ativados na aba **Configurações**:

- **Laboratório**: Dashboard, Correlação, Spread Hist., Ciclos, Heatmap, Backtesting.
- **Experimental**: AI Analista (sem validação estatística).
- **Removida**: Previsão, reprovada no backtest walk-forward ([docs/BACKTEST_PREVISAO.md](docs/BACKTEST_PREVISAO.md)).

Todas as abas:

| Aba | Função |
|-----|--------|
| Rotas | Encontra rotas lucrativas entre regiões |
| Arbitragem | Oportunidades de compra/venda entre hubs |
| Otimizador | Otimiza cargo com OR-Tools |
| Max Margem | Itens com maior margem líquida |
| Escassez | Itens com supply crítico vs demanda |
| Demanda/Oferta | Desequilíbrios de mercado (DSIF score) |
| Mov. Preços | Variações de preço nos últimos 30 dias |
| Orçamento | Alocação de capital por perfil de risco |
| Mercado Live | Preços em tempo real via ESI |
| Watchlist | Monitoramento de itens com alertas |
| Paper Trading | Simulação de trades sem ISK real |
| AI Analista | Análise de indicadores técnicos com IA |
| Comparador | Comparação de preços entre hubs |
| Configurações | Skills, taxas e preferências |
| Dashboard | Visão geral integrada |
| Multi-Hop | Rotas com múltiplas escalas |
| Correlação | Correlação de preços entre itens |
| Spread Hist. | Histórico de spread por item |
| Ciclos | Detecção de ciclos de mercado |
| Previsão | Previsão de preços (WMA + regressão linear + sazonalidade) |
| Market Making | Oportunidades de formação de mercado |
| Indústria | Cálculo de custo de manufatura com fórmula CCP |
| Backtesting | Teste de estratégias em dados históricos |
| Heatmap | Mapa de calor de 18 grupos de mercado |
| Station Trader | Scanner de oportunidades em estação |
| Catálogo | Catálogo completo de itens |
| Dados & Cache | Gerenciamento de downloads e banco histórico |
| Cinturão | Valoração do Survey Scanner: o que minerar, refinar em Jita × vender comprimido |
| Selling Tool | Réplica do 3.SELLING TOOL da planilha SquadB: assets na estação → menor sell da mesma estação → preço proposto (menor sell − degrau fixo da faixa) → statement `Nome    preço` |

### `eve_dashboard.py` — Market Terminal
Dashboard estilo Bloomberg com atualização em tempo real:
- Ticker animado com 14 itens de referência (PLEX, minerais, isótopos)
- Top oportunidades via `analyze_max_margin`
- Watchlist live com alertas visuais
- Comparação de preços entre 5 hubs (Jita, Amarr, Dodixie, Rens, Hek)
- Sinais de ciclo de mercado
- P&L do Paper Trading
- Status do banco de dados histórico

### `eve_analyst.py` — Market Analyst
Análise consolidada multi-fonte com relatórios exportáveis:
- Executa as 5 análises principais em paralelo
- **Conviction Score** (0–100): mede convergência entre análises
- Recomendação: **COMPRAR / VENDER / MONITORAR**
- Exportação para **Excel** (8 abas com formatação condicional)
- Exportação para **PDF** (A4 landscape com ReportLab)
- Integração com **Claude API** para análise em linguagem natural

---

## Requisitos

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

- Python 3.10+ (testado com 3.14)
- `tkinter` do sistema (no Ubuntu/Debian: `sudo apt install python3-tk`)
- Conexão com internet para a [EVE ESI API](https://esi.evetech.net)

> Se o Python do sistema for atualizado, o `venv` pode parar de funcionar (`ModuleNotFoundError`). Nesse caso, apague a pasta `venv/` e repita os comandos acima.

---

## Uso

```bash
source venv/bin/activate

# Aplicação principal
python3 eve_trade.py

# Dashboard (requer eve_trade.py na mesma pasta)
python3 eve_dashboard.py

# Analista com relatórios
python3 eve_analyst.py
```

---

## Estrutura

```
EveTrade/
├── eve_trade.py         # UI principal (Tkinter) + camada de dados (ESI, SQLite, CSV)
├── evetrade/            # Motor de cálculo SEM Tkinter, sem rede, sem estado global
│   ├── core/            #   taxas, margens, rotas, arbitragem, indústria, orçamento
│   └── snapshots.py     #   registro de sinais do Analyst (backtest prospectivo)
├── eve_dashboard.py     # Dashboard Bloomberg-style
├── eve_analyst.py       # Análise multi-fonte + relatórios PDF/Excel
├── eve_market.py        # API pública (re-exporta evetrade.core + análises com I/O)
├── eve_utils.py         # Helpers NaN-safe compartilhados
├── eve_route_map.py     # Mapa de rotas
├── eve_shopping_route.py# Rota de compras otimizada
├── tests/               # pytest offline (respostas calculadas à mão)
├── tools/               # backtests + belt_report.py + sell_tool.py (planilha SquadB)
├── docs/                # resultados publicados dos backtests
├── plan/                # plano de melhoria e status
├── pyproject.toml       # metadados, ruff, pytest
├── requirements.txt     # Dependências Python (requirements-dev.txt: + pytest, ruff)
└── eve_data/
    ├── watchlist.json   # Itens monitorados
    ├── paper_trades.json# Histórico de paper trades
    └── blacklist.json   # Itens excluídos das análises
```

Os arquivos de cache (`.db`, `.csv`, `cache_items.json`, `invTypes.csv`, `conviction_log.csv`) e o `config.json` são gerados localmente e não estão no repositório.

---

## Desenvolvimento

```bash
pip install -r requirements-dev.txt
pytest                 # testes offline (não acessam ESI nem o banco local)
ruff check .           # lint (completo em evetrade/, tests/, tools/; pyflakes nos eve_*.py)
python tools/backtest_forecast.py --out docs/BACKTEST_PREVISAO.md
python tools/backtest_conviction.py --out docs/BACKTEST_CONVICTION.md
python tools/belt_report.py survey.txt   # relatório do Survey Scanner (ou --json)
python tools/sell_tool.py --char "Big Marc L" --praca "Jita 4-4"   # Selling Tool (assets → preço proposto)
```

O CI do GitHub Actions roda `ruff` e `pytest` em Python 3.12 e 3.14 a cada push.

---

## Licença

[MIT](LICENSE)

---

## Configuração da API Key (Claude)

A chave da API Anthropic nunca é gravada em arquivo de texto. Ordem de leitura:

1. variável de ambiente `ANTHROPIC_API_KEY`;
2. keyring **seguro** do sistema operacional (Secret Service/GNOME Keyring, KWallet, macOS Keychain, Windows Credential Locker);
3. sem keyring seguro, a chave digitada fica só na memória da sessão.

Backends inseguros (`keyrings.alt`, incluindo o `PlaintextKeyring`) são recusados. Uma chave antiga encontrada no `config.json` é migrada para o keyring e apagada do arquivo. Configure na aba **AI Analista**.

---

## Cálculo de Custo Industrial

Implementa a fórmula oficial CCP:

```
me_combined  = ME_blueprint% + structure_mat_bonus%
qty_final    = ceil(qty_base × (1 - me_combined) × runs)
EIV          = Σ(adjusted_price × qty_final)
job_gross    = EIV × system_cost_index × (1 - structure_job_bonus)
SCC          = EIV × 0.04   ← 4% fixo CCP
facility     = job_gross × facility_tax
total_cost   = materiais + job_gross + SCC + facility
```

Materiais resolvidos em 5 camadas: cache SQLite → SDE local (`.bz2`) → Fuzzwork typematerials → Fuzzwork blueprint API → hardcoded.

---

## Selling Tool — réplica do `3.SELLING TOOL` da planilha SquadB

Motor em `evetrade/core/sell_tool.py` (puro) + camada de dados em `evetrade/sell_tool.py`
(tokens ESI, assets, livro da estação, nomes do SDE). Aba **SELLING TOOL** no app e CLI
`tools/sell_tool.py`.

- **Regra do preço:** `menor sell na mesma estação − degrau`, com degrau **fixo por faixa**
  (0,1% do piso da faixa): ≥ 1 bi → 1.000.000; 100 mi → 100.000; 10 mi → 10.000; 1 mi → 1.000;
  100 mil → 100; 10 mil → 10; 1 mil → 1; 100 → 0,1; resto → 0,01 — a coluna `MARK DOWN` da
  planilha. Não é 0,1% do preço: 999.999 ISK cai na faixa ≥ 100 mil e leva degrau 100 (0,01%).
- **Receita é bruta** (`preço × quantidade`): a planilha não desconta broker fee nem sales tax.
- **Filtros do nosso lado:** não entram naves montadas (`is_singleton`) nem quantidade ≤ 0
  (BPO vem −1). O livro da **região** mistura praças e citadel, então o menor sell é filtrado
  por `location_id == estação`; em estrutura (`station_id ≥ 10¹²`) usa o livro da própria
  estrutura (exige token com `esi-markets.structure_markets.v1` e acesso do personagem).
- Nome que não existe no `invTypes.csv` local cai em `POST /universe/names/` (tipo novo de
  evento). Item sem ordem de venda na estação entra na lista como «sem preço» e fica fora do
  statement.
- `--orders CSV` usa o CSV de `download_region_orders` em vez de consultar a ESI — cuidado com
  a idade do snapshot: em 22/12/2026 o mesmo item dava 4,3 mi no CSV de 08/12 e 93.940 ao vivo.

---

## Performance

| Otimização | Impacto |
|------------|---------|
| Cache de ordens em RAM (30 min) | Evita releitura de CSV a cada execução |
| ETag HTTP na ESI | Reduz tráfego em ~60–80% para endpoints estáveis |
| `_warm_hist_cache` O(1) | Uma query SQL aquece o cache RAM para toda a região |
| Cache SQLite de blueprints (24h) | Lookups offline após primeira consulta |
| SDE indexado localmente (7 dias) | 36.193 materiais disponíveis sem rede |
| Sort com `reorder_only=True` | 10–50× mais rápido ao ordenar colunas |
