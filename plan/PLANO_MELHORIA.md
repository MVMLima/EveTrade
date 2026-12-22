# Plano de melhoria — EVE Trade Suite

Data: 2026-11-10 · Base: revisão externa + medições no código atual (`main` @ 061dde9 + correções não commitadas).

**Objetivo:** transformar o app de "protótipo de pesquisa" em "ferramenta de decisão": todo número que pode
mover ISK precisa ter teste com resposta conhecida, erro visível e origem de dados datada.

---

## 1. Conferência da revisão

| Afirmação da revisão | Medido | Situação |
|---|---|---|
| ~23k linhas, `eve_trade.py` gigante | 23.171 linhas no total; `eve_trade.py` = 17.037 linhas, 543 `def` | Procede |
| UI e cálculo no mesmo módulo, dependentes de globals | `analyze_*` usam `REGIONS`, `_hist_cache` e a sessão ESI do módulo | Procede |
| `eve_market.py` é só re-export | 122 linhas de wrappers que chamam `eve_trade` | Procede |
| Zero testes, sem CI, sem LICENSE, sem pyproject | Confirmado | Procede (o `requirements.txt` já foi criado) |
| ~155 `except Exception` + 5 `except:` | 155 `except Exception` (122 em `eve_trade.py`) + 5 `except:` | Procede |
| Fallback do keyring vai para texto puro | `eve_trade.py:55-67` faz `set_keyring(PlaintextKeyring())`. **Além disso**, com `keyrings.alt` instalado, o `ChainerBackend` padrão já inclui `PlaintextKeyring` (prioridade 0.5) logo depois do SecretService. Se o SecretService falhar no `set_password`, a chave cai em arquivo sem aviso. | **Procede e é pior do que o descrito.** O `requirements.txt` criado nesta sessão instala `keyrings.alt`. |
| N+1 em `fetch_type_ids_bulk` | Confirmado | **Corrigido** (tabela SDE; 0 chamadas ESI para 23.103 itens) |
| Max Margem: filtra depois de truncar; lixo de 0,03 ISK | Confirmado (0 linhas com `min_vol=20`) | **Corrigido** (103 linhas; `min_buy_ratio=0.10`) |
| Sem data do CSV na UI | Só aparecia na aba Dados & Cache | **Corrigido** (9 abas) |
| 27 abas | 31 chamadas `nb.add` (inclui sub-abas) | Procede |
| Previsão / Conviction Score sem backtest | Nenhum backtest publicado para os dois. `backtest_strategy` existe, mas não valida esses sinais. | Procede |

---

## Status (2026-11-10, branch `fix/p0-hardening`)

| Item | Commit | Situação |
|---|---|---|
| Bugs 1–3 (N+1, Max Margem, data do CSV) | `945dcec` | feito |
| P0.1 keyring | `0588d78` | feito; `keyrings.alt` removido do venv |
| P0.2 testes de ouro | `0588d78` (+ `9c60167`, `19395a8`) | 43 testes offline; 5 falham no código antigo |
| P0.5 Rotas/Arbitragem | `0588d78` | `min_volume` respeitado; "Lucro Total min" padrão = 1 M ISK. Não havia ordens falsas: o lixo era lucro irrisório no topo do ranking por ROI |
| P0.3 erros visíveis | `9c60167` | falha de histórico ≠ "sem dado"; barra de status em vermelho; "ERRO" em Lucro/Dia; 0 `except:` puro. Os ~150 `except Exception` de UI/I/O restantes ficam para a P1 |
| P0.4 Experimental | `19395a8` | Previsão e AI Analista escondidos por padrão; aviso fixo no Analyst e nos relatórios |

### P1 (branch `refactor/p1`)

| Item | Commit | Situação |
|---|---|---|
| P1.2 pyproject + ruff + CI + LICENSE | `39fa9be` | feito; MIT; CI em 3.12 e 3.14 (roda após o push) |
| P1.1 motor sem Tkinter | `fe2fdc0` | **parcial**: `evetrade/core` com taxas, ordens, histórico, Max Margem, rotas, arbitragem, indústria e orçamento; saídas idênticas byte a byte ao código anterior com dados reais. **Falta**: Escassez, Demanda/Oferta, Mov. Preços, Market Making, Station Trader e a camada de dados (ESI, SQLite, CSV, SDE). `eve_trade.py` tem 16,7k linhas (meta < 10k não atingida) |
| P1.3 backtests | `5462138` | Previsão **reprovada** (skill −10% a −18% vs. passeio aleatório). Conviction: não testável no passado; o registro prospectivo começou (`eve_data/conviction_log.csv`) |
| P1.4 enxugar abas | `16014f7` | padrão 28 → 20 abas; Laboratório e Experimental opt-in; Previsão removida da UI (código mantido) |

### Revisão externa nº 2 (branch `fix/bait-and-route-depth`)

| Item | Commit | Situação |
|---|---|---|
| Isca a ~10% da venda (teto de 380,77%) | `c439af0` | compra < 0,6× média 30d **e** venda > 1,67× média 30d são descartadas; a revisão propôs só o lado da compra, mas aí a isca mudava de lado (200 de 200) |
| Profundidade na aba Rotas | `ff3a677` | Unid. exec., Lucro exec. (líq. de imposto), Lotes/dia |
| Ordenação de tabelas (bug desde a v14) | `ff3a677` | 12 tabelas: travava (iid=type_id) ou mostrava ordem diferente da lista (clique abria outro item) |
| Log do keyring headless | `ff3a677` | rebaixado para debug |

**Achados novos (a verificar antes de mudar):**
- Station Trader: `effective_sell` (limite de venda configurado) é calculado e nunca usado; a receita usa sempre o menor preço de venda atual.

**Achado anterior (a verificar no jogo antes de mudar):** `calculate_industry_cost` soma o ME do blueprint e o
bônus de material da estrutura (a CCP documenta como multiplicativo) e aplica a facility tax sobre
`job_gross` (no cliente atual parece ser sobre o EIV). `tests/test_industry.py` fixa o comportamento atual
e marca esses dois pontos.

### Revisão externa nº 3 (branch `feat/carga-e-profundidade`)

| Item | Situação |
|---|---|
| `unid_executavel` ignorava o porão | `execution_depth(max_volume_m3=...)` limita as unidades ao que cabe, mantendo primeiro as de maior lucro/un; nova coluna `m3_executavel` ("m³ exec." na aba Rotas) |
| "Vol max (m3)" descartava a rota | agora limita a carga em vez de excluir; item volumoso continua listado com as unidades que cabem |
| **Bug encontrado no caminho** | campo "Vol max (m3)" vazio chega como `0` e o filtro antigo (`total_volume > 0`) zerava a aba Rotas: medido no commit `a582ec1`, 0 rotas com o campo limpo contra 108 preenchido. Corrigido: `0` agora significa "sem limite", como em `_fread_limit` |
| Spread decorativo na Max Margem | nova coluna `dias_oferta` = volume à venda ÷ giro diário (variou de 0,1 a 78 dias nos itens do topo). Filtro de assimetria compra/venda **não** foi implementado: medido nos 60 primeiros, o skew é dominado por lances-lixo profundos (10 M de unidades a 0,01 ISK), então cortaria item bom e manteria ruim |

---

## 2. Prioridades

### P0 — Segurança e números corretos (fazer primeiro)

**P0.1 Chave da API nunca em texto puro**
- Remover `keyrings.alt` do `requirements.txt` e desinstalar do venv.
- `eve_trade.py:55-67`: apagar o fallback `PlaintextKeyring`. Aceitar só backends seguros (rejeitar `keyrings.alt.*` e `keyring.backends.fail`).
- Sem backend seguro: ler `ANTHROPIC_API_KEY` do ambiente, ou guardar a chave só em memória durante a sessão. Mostrar isso na aba Configurações.
- Verificar se já existe um arquivo em texto puro (`~/.local/share/python_keyring/`). Se existir, avisar e oferecer apagar.
- **Aceite:** um teste com backend falho confirma que nenhum arquivo é escrito; o README volta a ser verdadeiro.

**P0.2 Testes de ouro dos cálculos que movem ISK** (antes de qualquer refatoração)
- Criar `tests/` com pytest e ordens sintéticas de resposta calculada à mão:
  1. `analyze_max_margin`: taxas, ordem filtro→corte, `min_buy_ratio`, `min_vol`.
  2. `find_routes` / `match_orders_granular`: lucro, volume realizável, m³.
  3. Custo industrial (fórmula CCP: ME, EIV, SCC 4%, facility tax).
  4. `analyze_budget` ou arbitragem: alocação respeitando o orçamento.
- O histórico e a ESI são substituídos por fakes (`monkeypatch` de `_get_hist_cached`, `esi_get`, `esi_post`). Nenhum teste acessa a rede.
- **Aceite:** `pytest` passa em menos de 10 s; reverter o bug do Max Margem faz pelo menos um teste falhar.

**P0.3 Erro visível ≠ "sem dado"**
- Auditar os 155 `except Exception` em três classes: (a) UI/cosmético: mantém com `log.debug`; (b) caminho de cálculo: deve marcar a linha ou o resultado como erro; (c) I/O de rede: retry ou erro contado.
- Nos `analyze_*`, uma falha de histórico vira campo `status="erro_hist"` em vez de `None`. A barra de status mostra "N itens com erro".
- Trocar os 5 `except:` por exceções específicas.
- **Aceite:** com um fake de histórico que lança exceção, a tabela mostra "erro" e o contador aparece.

**P0.4 Rebaixar o que parece rigoroso e não é**
- Abas Previsão, Conviction Score (`eve_analyst.py`) e AI Analista passam a ficar atrás de um interruptor "Experimental" (desligado por padrão), com aviso fixo: "sem validação estatística".
- **Aceite:** a instalação padrão não mostra esses números sem o aviso.

**P0.5 Mesmo filtro de sanidade em Rotas e Arbitragem**
- Verificar se `find_routes` e a arbitragem também aceitam ordens simbólicas (a revisão viu "topo da lista é lixo" em Rotas).
- Se aceitarem, aplicar a regra de `min_buy_ratio` / profundidade mínima e cobrir com teste do P0.2.

### P1 — Estrutura que permite testar e mudar com segurança

**P1.1 Extrair o motor de cálculo para um pacote sem Tkinter** (incremental, uma função por commit)
```
evetrade/
  core/      fees.py, orders.py (build_order_index), margin.py, routes.py, industry.py, budget.py
  data/      esi.py (sessão, ETag), history_db.py (SQLite), orders_csv.py, sde.py
  analysis/  shortage.py, demand_supply.py, market_making.py, cycles.py (experimental)
ui/          eve_trade.py passa a só montar abas e chamar evetrade.*
```
- O histórico é injetado como parâmetro (`hist_provider`), em vez de vir do `_hist_cache` global.
- `eve_market.py` vira a API real, ou é substituído por `evetrade/__init__.py`.
- Ordem: `fees` → `orders` → `margin` → `routes` → `industry` → resto. Os testes do P0.2 protegem cada passo.
- **Aceite:** `python -c "import evetrade.core"` funciona sem `tkinter`; `eve_trade.py` fica abaixo de 10k linhas no fim da P1.

**P1.2 Projeto mínimo profissional**
- `pyproject.toml` (deps, ruff, pytest), `ruff check` sem erros nos módulos novos.
- GitHub Actions: ruff + pytest em cada push.
- `LICENSE`: **decisão sua** (MIT, GPL ou "todos os direitos reservados").

**P1.3 Validar ou remover os sinais experimentais**
- Backtest walk-forward da Previsão contra um baseline ingênuo (preço de amanhã = preço de hoje). Métricas: MAE e acerto de direção.
- Conviction Score: mostrar se scores altos tiveram retorno maior nos 7 e 30 dias seguintes, usando o histórico do SQLite.
- Regra: se não bater o baseline com margem clara, a aba sai do app. Publicar os números em `docs/`.

**P1.4 Enxugar a interface**
- Proposta de núcleo (9 abas): Rotas, Arbitragem, Max Margem, Station Trader, Market Making, Indústria, Watchlist, Dados & Cache, Configurações.
- O restante vai para um menu "Laboratório" ou é removido. **Decisão sua:** quais você realmente usa?

### P2 — Qualidade de vida

- Expor `min_buy_ratio` e profundidade mínima (ISK na ponta de compra) na aba Max Margem.
- Histórico de git: commits pequenos (Conventional Commits) e um `docs/DECISOES.md` que transforme os comentários `FIX:` e as medições espalhadas no código em registro de decisões.
- `CHANGELOG.md` a partir da v15.
- Painel de log de erros na UI (os últimos N `log.warning`/`log.error`).

---

## 3. Ordem de execução sugerida

| # | Item | Esforço | Depende de |
|---|---|---|---|
| 0 | Commit das 3 correções já feitas | 5 min | — |
| 1 | P0.1 keyring | 1 h | — |
| 2 | P0.2 testes de ouro (4 cálculos) | 4–6 h | — |
| 3 | P0.5 sanidade em Rotas/Arbitragem | 1–2 h | 2 |
| 4 | P0.3 erros visíveis (caminho de cálculo primeiro) | 3–4 h | 2 |
| 5 | P0.4 interruptor Experimental | 1 h | — |
| 6 | P1.2 pyproject + ruff + CI | 1–2 h | 2 |
| 7 | P1.1 extração do motor (incremental) | 2–4 dias | 2, 6 |
| 8 | P1.3 backtests | 1–2 dias | 7 |
| 9 | P1.4 enxugar abas | 2–4 h | 8 + decisão sua |
| 10 | P2 | contínuo | — |

## 4. Fora de escopo agora

- Trocar Tkinter por outro framework: não resolve nenhum dos problemas acima.
- Reescrever do zero: o motor de dados (ETag, SQLite, warm cache, fórmula CCP) está bom; a dívida está nas camadas de cima.
- Otimizações de desempenho adicionais: o gargalo real (N+1) já saiu.

## 5. Decisões pendentes (suas)

1. Licença do projeto.
2. Quais abas você usa de fato (para o P1.4).
3. Se Previsão/Conviction devem ser escondidos já (P0.4) ou só depois do backtest (P1.3).

---

## 6. Rodada 2026-11-28 — Station Trader (P0)

Base: `main` @ a582ec1, livro de The Forge baixado às 17:32 (-05) com 419.757 ordens
(33.363 delas em estrutura privada). Todos os números abaixo saíram desse snapshot.

**O que estava errado (medido, não inferido)**

| Defeito | Medição |
|---|---|
| `Limit Buy to P.Low %` alterava o custo: `min(bid, p_low*0,9)` | com p_low = 0,01 ISK o custo virava 0,009 e o ROI saía em 65.169.902.812%; 231 de 904 linhas com ROI > 1.000% |
| Nenhum filtro de praça | 278 de 904 linhas tinham uma das pontas fora do Jita 4-4; 8% do livro em citadel |
| Sem guarda de isca | bid de 0,01 ISK virava custo e o item entrava no topo |
| `skip_expired` e `use_ranged_buy` | aceitos na assinatura e nunca lidos — dois checkboxes inertes |
| `effective_sell` calculado e não usado | "Limit Sell to P.High" não tinha efeito nenhum |
| `buy_units_day` = `sell_units_day` = `daily_vol` | duas colunas com o mesmo número |
| `bvs_ratio` por contagem de ordens | docstring dizia volume |
| `share_region` fixo em 100,0 e `n_sellers` contando praças | rótulos falsos |
| Default de giro em 5 un/dia | 617 de 904 linhas abaixo de 150/dia |

**O que mudou**

1. Custo = melhor bid da praça; receita = menor anúncio da MESMA praça. Nenhum
   filtro altera preço — `limit_buy_plow`/`limit_sell_phigh` agora descartam o item.
2. `station_id` (default Jita 4-4 na UI) e descarte de `location_id >= 10**12`,
   com contagem do que caiu (`stats`).
3. Guarda de isca nos dois lados contra a média de 30 registros (0,60× / 1,67×),
   ligada por default.
4. Piso de ciclo explícito (`min_cycle_roi`, default 2%): ROI já líquido de
   2×broker + sales tax, com campo para a tax **medida no journal**.
5. `bvs_ratio` por volume; `bid_depth`/`ask_depth` a ±3% substituem as duas colunas
   duplicadas; `purchase_units` limitado pela profundidade e pelo giro.
6. Defaults revistos: giro 150/dia, ROI de período e B/S desligados (o B/S com base
   em volume derrubava 342 → 47 linhas sem justificativa econômica).
7. Coluna `Ciclo %` na tabela e rodapé com o que foi descartado.
8. Nomes resolvidos pelo SDE em disco quando `cache_items.json` está vazio
   (medido: 8 entradas) — a tabela mostrava type_id em vez de nome.

**Antes → depois (mesmo livro)**

| | Antes | Depois |
|---|---|---|
| Linhas | 904 | 342 |
| ROI máximo | 65.169.902.812% | 65,5% |
| Linhas com ROI > 1.000% | 231 | 0 |
| Linhas com giro < 150/dia | 617 | 0 |
| Ponta fora da praça | 278 | 0 (41.741 ordens filtradas) |
| Topo | `Domination EMP XL` (bid 0) | `Gravid Gas Cloud Scoop Mutaplasmid`, 65,5% |

**Verificação contra a ESI ao vivo (book walk na 4-4):** 22999 → 825/1.091 ·
23045 → 1.975/2.926 · 35660 → 8.724/22.420 — idêntico ao que o scanner imprime.

**Testes:** `tests/test_station_trader.py` (17 casos com valores calculados à mão),
suíte total em 78 testes, `ruff` limpo.

**Fica para a P1 (não entrou nesta rodada):** ordenação padrão por lucro/dia,
filtro de `duration == 365` (ordem NPC), med7/med30, período em dias corridos em
vez de registros e `group_name`/`category_name` no fallback do SDE (o
`invTypes.csv` traz esses nomes por `groupID`/`categoryID`, que o
`load_sde_types` não carrega).

---

## 7. Rodada 2026-11-28 (2) — Station Trader P1

Mesmo snapshot de livro (The Forge, 419.757 ordens, 17:32 -05), histórico com
último dia 2026-11-27.

**O que entrou (issue #4)**

| Item | Como ficou |
|---|---|
| Lucro/dia | `min(purchase_units, captura × giro) × lucro/un`, captura na UI (default 10%), coluna `Lucro/dia` e ordenação padrão por ela |
| Estabilidade | med7/med30 (0,85–1,20) como filtro, checkbox ligado por default |
| Ordem NPC | `duration == 365` marcada no `risk_flag` e filtrável ("Excluir ordem NPC") |
| Janela de preço | em **dias corridos**; se o banco estiver atrasado cai para "últimos N registros" e o rodapé avisa |
| Ordenação | primeiro clique numa coluna numérica agora começa **descendente** |
| Grupo/Categoria | `invGroups.csv` + `invCategories.csv` no `load_sde_types` (53.941 tipos com nome de grupo e categoria) |

**Duas decisões que a medição forçou**

1. **Estabilidade por registro, não por dia.** Com janela de 7 dias corridos, 15.713 de ~18 mil itens ficavam sem 3 dias com negócio e eram descartados por falta de amostra, não por instabilidade. Por registro a rejeição cai para 5.571.
2. **D.O.S. em 60 dias.** O limiar 30 (herdado) passou a marcar 38 de 48 linhas depois que o giro ficou honesto — flag que pega 79% da lista não informa nada. Em 60 dias marca 22 de 48.

**Giro por dia corrido muda a escala da lista.** Antes o giro era `soma / nº de dias com negócio`; agora é `soma / dias da janela`. Consequência medida: itens acima de 150 un/dia caem de **2.898 para 1.247**, e a lista vai de 342 (P0) para **59** linhas só por isso — não é regressão, é o giro antigo inflado por dias velhos de item parado. Com estabilidade e NPC ligados: **48 linhas**.

**Antes → depois (P1 completo)**

```
Compressed Gelidus         lucro/dia 12,82M  un/dia    129  ROI 10,4%  estab 1,17
Compressed Glare Crust     lucro/dia  5,51M  un/dia     72  ROI 30,6%  estab 0,96
Compressed Fullerite-C28   lucro/dia  3,68M  un/dia  5.668  ROI  3,9%  estab 1,11
```

**Verificação na ESI ao vivo (18:5x):** 28439 → 208.400/325.300 (igual);
62402 → 9.615/11.780 (1 tick); **28437 → ask caiu de 550.000 para 399.000 em
menos de 1 h**, e nesse preço o item fica em prejuízo (−35.737/un). É o retrato
do risco de snapshot: a linha #1 já não existe. Rodar de novo antes de postar.

**Testes:** 11 casos novos em `tests/test_station_trader.py` (28 no arquivo,
89 na suíte), `ruff` limpo, GUI conferida sob Xvfb com 48 linhas, nomes, grupo
("Ice") e categoria ("Asteroid") preenchidos.

### Correção de leitura (mesma rodada): o número depende da cobertura do histórico

Ao atualizar o app no desktop, a mesma tela devolveu **154 linhas** contra as 48
do notebook. Não era divergência de código — era o banco de histórico:

| | Notebook | Desktop .12 |
|---|---|---|
| Tipos com linha em 2026-11-27 | 18.074 | 171 |
| Tipos com linha em 2026-11-20 | 43 | 3.496 |
| Total de tipos (The Forge) | 18.118 | 16.242 |

O notebook tem o **dia mais recente para quase todo mundo e quase nada de
histórico**; o desktop tem o contrário (**histórico fundo, último dia parcial**).
Com uma linha por item na janela de 14 dias, `giro = volume/14` subestima e o
filtro de estabilidade roda em cima de amostra de 1 dia. Consequências medidas
no notebook: 3.531 descartes por volume e 1.048 por "sem amostra".

O que mudou por causa disso: o filtro de estabilidade agora separa
**`sem_amostra`** (menos de 3 linhas na janela) de **`estabilidade`** (med7/med30
fora da faixa), e o rodapé mostra os dois. Item sem histórico não é item
instável — e a lista curta agora diz de qual dos dois se trata.

**Pendência operacional:** sincronizar o histórico do notebook (The Forge) antes
de usar os números de lucro/dia de lá. O valor de referência é o do desktop
(histórico completo): 154 linhas, topo Imperial Light Token (lucro/dia 171,4M,
estab 0,99) — livro fino, conferir profundidade antes de postar.

### Resultado do backfill (notebook, 28/11)

`tools/backfill_history.py --region 10000002 --min-rows 30 --threads 8`:
**5.074 itens gravados, 1.520 sem negociação, 0 erros em 6,3 min**. O script só
acrescenta (`INSERT OR IGNORE`), não reescreve linha existente.

| | antes | depois |
|---|---|---|
| Tipos com 1 linha | 2.608 | 9 |
| Tipos com linha em 2026-11-20 | 43 | 1.052 |
| Tipos com ≥ 30 linhas | 13.052 | 14.370 |
| Descartes por "sem amostra" | 1.048 | 235 |
| Linhas na tela | 48 | 55 |

**O desktop continua com o banco atrasado** e isso aparece no funil dele: 11.950
itens caem em `sem_hist` (histórico termina antes da janela de 14 dias), contra
273 no notebook. As 154 linhas de lá vêm de um subconjunto menor e bem coberto,
não de um mercado maior. Para igualar: rodar o sync normal (aba Dados & Cache)
naquela máquina, que baixa os dias faltantes de ~12 mil itens.

**Por que o sync normal não resolvia no notebook:** `sync_history_db` só busca
dias MAIS NOVOS que o último registro de cada item. Item que entrou com uma linha
de 27/11 já está "em dia" e nunca ganha histórico — daí o backfill separado.

### Aba CINTURÃO — Survey Scanner (17/12/2026, branch `feat/scanner-cinturao`)

Lê o texto do Survey Scanner (nome do minério + quantidade em unidades por asteroide,
aceitando também lista simples e a colagem TAB com distância/volume) e responde quanto o
cinturão vale, o que minerar primeiro e, por minério, se rende mais **refinar em Jita**
(estação NPC 50%) ou **comprimir e vender o comprimido** — sempre no livro de compra do
Jita 4-4 (ESI ao vivo), andando a escada de ordens (não o topo, não a média de 30d).

- `evetrade/core/belt.py` (puro): `reprocess_yield`, `parse_survey`, `walk_buy_book`,
  `compute_belt`. Refino por lote (`portion_size` = 100), piso por mineral; comprimir
  preserva a contagem de unidades; shortfall quando o livro é raso (rota `incomplete`).
- `evetrade/ore.py` (I/O, stdlib): catálogo SDE (invTypes, invTypeMaterials, invGroups,
  invCategories — 187 minérios: categoria Asteroid, published, sem Ice/Compressed/Blueprint;
  compressed_tid = "Compressed <nome>" no mesmo grupo, compressed_volume do próprio tipo) e
  livros de compra da ESI paginados por `X-Pages`, filtrados em `60003760`, cache 300 s.
- `tools/belt_report.py`: CLI (`--json`, `--base npc|athanor|athanor_rig|tatara|tatara_rig`,
  skills e taxas); `format_report` em pt-BR.
- Aba **CINTURÃO** em `eve_trade.py`: Text para colar o scanner, parâmetros (base de refino,
  Reprocessing 5, Efficiency 4, skill do minério 0, imposto de refino 5%, sales tax 3,375% —
  os níveis do Big Marc L), tree com rota/ISK/m³/valor/share e detalhe por minério.

**Conferência independente (17/12/2026, 22:58):** cinturão sintético 100k Veldspar + 50k
Scordite II-Grade + 20k Plagioclase + 10k Omber → total 3.894.857,12 ISK idêntico ao oráculo
externo (livro ESI lido direto, sem passar pelo app): Omber 1.196.217,50 (comprimir, 199,37
ISK/m³) · Scordite II 884.601,87 · Veldspar 1.079.301,25 · Plagioclase 734.736,50; refinar
tudo 3.036.281,65. Kernite com 5/5/5 Athanor+rig vira REFINAR (171,52 vs 161,93 ISK/m³) —
a rota certa muda com yield e livro. GUI conferida sob Xvfb (29 abas, 5 linhas com Kernite,
headings e resumo corretos). Testes: 51 novos (28 belt + 14 ore + 9 CLI), 186 na suíte,
ruff limpo.

**Revisão independente (Claude CLI) e arbitragem:** apontou falha transitória de ESI sem
retry e CSV do SDE vencido sem rede derrubando a aba — corrigidos (reconsulta única dos
tipos que falharam; fallback para o CSV existente) e o resumo da aba passa a contar erros
de ESI. A alegação de alta de que "100 crus viram 1 comprimido" foi **refutada** pelo
próprio SDE: `Compressed Veldspar` tem `portionSize` 100, receita 400 Trit por 100
comprimidas e volume 0,001 m³ (= 0,1/100), e o livro paga ~11 ISK/un contra ~1.500 ISK
por 100 crus — 1:1 com volume 100× menor. Limitações aceitas: espaço como separador de
milhar não cobre linha com distância sem unidade (linha vira `ignored`, não número
errado), `min_volume` da ordem é ignorado e a skill de minério é uma só para todos.

### Aba SELLING TOOL — réplica da planilha SquadB (22/12/2026, branch `feat/selling-tool`)

Réplica do método da aba `3.SELLING TOOL` do `EVE ONLINE Excel workbook v1.6` (SquadB/
CEOPyrex, CC BY 4.0): assets do personagem na estação → **menor sell na mesma estação** →
preço proposto = `menor sell − degrau`, degrau **fixo por faixa** (0,1% do piso da faixa; IFS da
planilha: ≥ 1 bi → 1.000.000; 100 mi → 100.000; 10 mi → 10.000; 1 mi → 1.000; 100 mil → 100;
10 mil → 10; 1 mil → 1; 100 → 0,1; resto → 0,01) → statement `Nome    preço` (4 espaços, como a
coluna M). Ex.: 999.999 ISK está na faixa ≥ 100 mil → degrau 100 (0,01% do preço).
Receita é **bruta**: a planilha não desconta broker/sales tax em nenhuma fórmula.

- `evetrade/core/sell_tool.py` (puro): `undercut_step`, `proposed_price`, `assets_at_station`,
  `min_sell_at_station`, `sell_plan`, `format_price`, `format_statement`.
- `evetrade/sell_tool.py` (I/O, stdlib): token do personagem (SSO com persistência da rotação
  do refresh token: realpath + mkstemp 0600 + replace, cache curto do access token), assets
  paginados por `X-Pages`, menor sell por tipo na estação NPC (`/markets/{region}/orders`
  filtrado por `location_id`), livro de estrutura (`station_id ≥ 10^12`) baixado **uma vez**
  inteiro (`/markets/structures/{id}/` só aceita `page`, não `type_id` — conferido no openapi
  da ESI) e filtrado localmente; retry com backoff para 420/429/5xx; nomes do SDE
  (`invTypes.csv`) com fallback `POST /universe/names/` para tipo ausente do CSV. Erro de ESI
  por tipo é marcado na linha (`error` + `totals.itens_com_erro`) e sai da conta de «sem preço».
- `tools/sell_tool.py`: CLI (`--char`, `--praca`, `--estacao`, `--regiao`, `--orders CSV`,
  `--sep planilha|tab`, `--top N`, `--json`); estação de hub conhecido resolve a região,
  estação desconhecida fora de estrutura exige `--regiao` (sem default silencioso).
- Aba **SELLING TOOL** em `eve_trade.py`: combo de personagem (tokens), praça (HUB_STATIONS),
  station_id editável, botão RECARREGAR (limpa cache), tree Item/Qtd/Menor sell/Degrau/Preço
  proposto/Receita bruta, statement em Text e botão COPIAR. A região sai do station_id quando
  ele é um hub conhecido. Não entram naves montadas (`is_singleton`) nem quantidade ≤ 0.

**Conferência independente (22/12/2026, 16:27):** LuaLilika em Jita 4-4 → 6 itens, 12 un,
receita bruta 823.310 ISK; conferido na ESI direto (sem o app): 98229 menor sell 93.940
(proposto 93.930) · Merlin (603) 165.900 (proposto 165.800) · 4 boosters AIR sem ordem de
venda na estação (0 ordens confirmadas). O tipo 98229 (Basic 'Brainfreeze' Cerebral
Accelerator) não existe no `invTypes.csv` de 25/11 — o fallback da ESI resolveu o nome.
Estrutura L-VXTK (1038918568988, Big Marc L): 80 tipos no hangar, 8 ordens no livro da
estrutura, nenhuma dos itens → 80 "sem preço" (correto; a estrutura não é mercado).
GUI conferida sob Xvfb com linha sintética (tags, statement, resumo) e caminho real (6 linhas).
Testes: 50 novos (42 motor/dados + 8 CLI), 236 na suíte, ruff limpo.

**Revisão independente (Claude CLI, 22/12/2026):** apontou 17 itens; aplicados os de peso —
livro de estrutura baixado uma vez (o endpoint não aceita `type_id`; o código repetia o livro
inteiro por tipo), retry 420/429/5xx, assets por `X-Pages` (a heurística `len<1000` quebrava
quando o total era múltiplo de 1000), `mkstemp` 0600 + cache de access token, `personagens()`
tolera entrada torta no `eve_esi.json`, nome vazio no SDE dispara o fallback, erro de ESI
marcado por linha, CLI sem fallback silencioso de região e `--char` validado contra os tokens,
botão RECARREGAR na aba. Corrigida a redação do degrau: é fixo por faixa (0,1% do piso), não
0,1% do preço — 999.999 ISK leva degrau 100. Não aceito: 404 de livro como erro (a ESI devolve
404 para página sem ordens), filtro de `location_flag` nos assets (a planilha também não
filtra; `Deliveries` no hangar ainda é vendável).
