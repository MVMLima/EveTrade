#!/usr/bin/env python3
"""Servidor web do módulo industrial do EveTrade.

Interface mínima, só leitura, sobre `evetrade/core/industry.py` e as funções de
dados de `eve_trade.py`: calculadora de custo de manufatura com materiais,
preços de mercado e taxa de instalação.

  python web/industry_server.py --port 8009

Rotas:
  GET  /                       página (HTML + JS)
  GET  /api/meta               regiões, hubs e personagens com token ESI
  GET  /api/blueprint?tid=..   materiais do blueprint/produto + preços
  GET  /api/personagens        lista de personagens (tokens em ~/.hermes/.secrets/eve_esi.json)
  GET  /api/lote?char=..       BPO/BPC do personagem já calculados (custo, venda, lucro)
  GET  /api/estoque?char=..    hangar do personagem item a item, com piso por blueprint
  POST /api/calc               custo total a partir dos materiais retornados
"""
import argparse
import json
import math
import os
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

import eve_trade as et  # noqa: E402

HUB_SISTEMAS = [
    ("Jita 4-4", 30000142),
    ("Outuni (fábrica)", 30000135),
    ("Amarr VIII", 30002187),
    ("Dodixie IX", 30002659),
    ("Rens VI", 30002510),
    ("Hek VIII", 30002053),
    ("Perimeter", 30000144),
]

# Construção e venda sempre em Jita 4-4: preço de região mistura citadel e
# transforma margem de 17% em 45%. A estação é única e explícita.
REGIAO_MERCADO = 10000002
ESTACAO_MERCADO = 60003760  # Jita 4-4
ALPHA_CLONE_TAX = 0.0025    # 0,25% do EIV, cobrado em conta Alpha

_lock = threading.Lock()
_cache: dict = {}
_item_cache: dict = {}

# ── ESI autenticada: BPO/BPC por personagem ───────────────────────────────────
# Os tokens ficam no mesmo arquivo que os crons de indústria usam
# (~/.hermes/.secrets/eve_esi.json, 600). Se o refresh devolver um token novo,
# grava de volta: refresh_token rotacionado e não persistido quebra a cadeia
# para os crons também.
ARQ_ESI = os.path.expanduser("~/.hermes/.secrets/eve_esi.json")
UA = "hermes-evetrade-web/1.0 (mvmlima@hotmail.com)"
TOKEN_URL = "https://login.eveonline.com/v2/oauth/token"
ESI_URL = "https://esi.evetech.net/latest"
TTL_BPS = 300        # lista de blueprints do personagem
TTL_PRECO = 600      # preço por type_id (Fuzzwork, agregado da estação)
TTL_ATIVOS = 300     # assets do personagem (estoque)
TAXA_VENDA_PADRAO = 3.4   # % — venda no book de compra não paga broker, só sales tax
MARGEM_MIN_PADRAO = 0.0   # % — margem mínima sobre o custo no piso de venda

# Locais que contam como "disponível" para um job em Outuni sem hauling.
JITA_4_4 = 60003760
OUTUNI = 1052142332335

# Só estas categorias podem ter receita de blueprint. O resto (mineral, PI,
# salvage, skill) não chega a consultar o SDE — antes, 148 itens sem receita
# custavam ~0,6 s cada em fallback de rede e a rota levava 88 s.
CATEGORIAS_MANUFATURAVEIS = frozenset({
    "Module", "Ship", "Charge", "Drone", "Deployable", "Fighter",
    "Structure", "Subsystem",
})

_lock_auth = threading.RLock()
_tokens: dict = {}       # cid -> (access_token, expira_em)
_bps_cache: dict = {}    # cid -> (ts, lista)
_precos_cache: dict = {}  # tid -> (ts, {sell_min, buy_max})
_locais_cache: dict = {}  # location_id -> nome
_ativos_cache: dict = {}  # cid -> (ts, lista de assets)


def _personagens() -> list:
    """Personagens com token no arquivo de segredos — nada além disso é exposto."""
    try:
        with open(ARQ_ESI, encoding="utf-8") as f:
            store = json.load(f)
    except (OSError, ValueError):
        return []
    return [{"id": int(cid), "nome": d.get("nome") or str(cid)}
            for cid, d in store.items() if d.get("refresh_token")]


def _access(cid: int) -> str:
    agora = time.time()
    with _lock_auth:
        tok = _tokens.get(cid)
        if tok and tok[1] > agora + 60:
            return tok[0]
        with open(ARQ_ESI, encoding="utf-8") as f:
            store = json.load(f)
        rec = store.get(str(cid))
        if not rec:
            raise ValueError(f"personagem {cid} sem token em {ARQ_ESI}")
        corpo = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "refresh_token": rec["refresh_token"],
            "client_id": rec["client_id"],
        }).encode()
        req = urllib.request.Request(TOKEN_URL, data=corpo, headers={
            "Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as r:
            novo = json.load(r)
        if novo.get("refresh_token") and novo["refresh_token"] != rec["refresh_token"]:
            store[str(cid)]["refresh_token"] = novo["refresh_token"]
            # realpath: ARQ_ESI é symlink para a pasta sincronizada; os.replace
            # sobre o link o trocaria por arquivo comum e mataria o sync.
            destino = os.path.realpath(ARQ_ESI)
            tmp = destino + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(store, f, indent=2)
            os.chmod(tmp, 0o600)
            os.replace(tmp, destino)
        _tokens[cid] = (novo["access_token"], agora + float(novo.get("expires_in") or 1200))
        return novo["access_token"]


def _esi_auth(caminho: str, cid: int):
    req = urllib.request.Request(ESI_URL + caminho, headers={
        "Authorization": "Bearer " + _access(cid), "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _blueprints(cid: int) -> list:
    with _lock:
        item = _bps_cache.get(cid)
        if item and time.time() - item[0] < TTL_BPS:
            return item[1]
    dados = _esi_auth(f"/characters/{cid}/blueprints/", cid)
    with _lock:
        _bps_cache[cid] = (time.time(), dados)
    return dados


def _local_nome(loc_id: int, cid: int) -> str:
    if loc_id in _locais_cache:
        return _locais_cache[loc_id]
    nome = ""
    try:
        if 60_000_000 <= loc_id < 64_000_000:          # estação NPC: público
            with urllib.request.urlopen(f"{ESI_URL}/universe/stations/{loc_id}/",
                                        timeout=15) as r:
                nome = json.load(r).get("name", "")
        else:                                          # estrutura: exige token
            nome = _esi_auth(f"/universe/structures/{loc_id}/", cid).get("name", "")
    except Exception:
        nome = ""
    _locais_cache[loc_id] = nome
    return nome


def _precos(tids: list) -> dict:
    """{tid: {sell_min, buy_max}} em Jita 4-4, via agregado do Fuzzwork.

    Uma chamada por 300 ids em vez de uma por item: com 20 personagens e 40
    blueprints a versão item-a-item estoura o tempo de carregamento da página.
    """
    agora, out, buscar = time.time(), {}, []
    for t in tids:
        c = _precos_cache.get(t)
        if c and agora - c[0] < TTL_PRECO:
            out[t] = c[1]
        else:
            buscar.append(t)
    for i in range(0, len(buscar), 300):
        lote = buscar[i:i + 300]
        url = (f"https://market.fuzzwork.co.uk/aggregates/?station={ESTACAO_MERCADO}"
               f"&types={','.join(map(str, lote))}")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                d = json.load(r)
        except Exception:
            continue
        for k, v in (d or {}).items():
            par = {"sell_min": float((v.get("sell") or {}).get("min") or 0),
                   "buy_max": float((v.get("buy") or {}).get("max") or 0)}
            out[int(k)] = par
            _precos_cache[int(k)] = (agora, par)
    return out


def _params(q: dict) -> dict:
    def num(chave, padrao=0.0):
        try:
            return float(q.get(chave, [padrao])[0])
        except (TypeError, ValueError):
            return padrao

    return {
        "sistema": int(num("sistema", 30000142)),
        "sci": q.get("sci", [""])[0],
        "taxa": num("taxa", 0.25),
        "bmat": num("bmat", 0.0),
        "bjob": num("bjob", 0.0),
        "alpha": q.get("alpha", ["0"])[0] in ("1", "true", "True"),
        "taxa_venda": num("taxa_venda", TAXA_VENDA_PADRAO),
        "margem": num("margem", MARGEM_MIN_PADRAO),
        "runs_bpo": max(1, int(num("runs_bpo", 1))),
    }


def _piso_un(custo_un: float, p: dict) -> int:
    """Preço bruto mínimo que devolve custo + margem, líquido de sales tax.

    Ceil porque o book não aceita centavo e piso arredondado para baixo vira
    prejuízo de 1 ISK por unidade. Compartilhado por /api/lote e /api/estoque
    para as duas telas nunca divergirem na mesma fórmula.
    """
    if not custo_un or p["taxa_venda"] >= 100:
        return 0
    return math.ceil(custo_un * (1 + p["margem"] / 100.0)
                     / (1 - p["taxa_venda"] / 100.0))


def _lote(cid: int, p: dict) -> dict:
    """BPO/BPC do personagem, cada um já com custo, venda e lucro calculados.

    O cálculo usa o MESMO `calculate_industry_cost` do cartão manual — muda só a
    origem do ME (vem do blueprint do personagem) e o número de runs (BPC usa os
    runs que restam na cópia; BPO usa `runs_bpo`, 1 por padrão).
    """
    bps = _blueprints(cid)
    indices = _indices()
    sci = indices.get(p["sistema"], {}).get("manufacturing")
    if sci is None:
        raise ValueError("Sistema sem índice de manufatura na ESI.")
    if p["sci"] not in (None, ""):
        sci = float(p["sci"]) / 100.0

    receitas, avisos = {}, []
    for b in bps:
        try:
            receitas[b["type_id"]] = et.fetch_blueprint_materials(b["type_id"])
        except Exception as exc:
            receitas[b["type_id"]] = {"materials": [], "erro": str(exc)}
    itens = _itens()
    adj = _adj_prices()

    tids = set()
    for r in receitas.values():
        tids.update(m["type_id"] for m in r.get("materials") or [])
    produtos = {}
    for b in bps:
        r = receitas[b["type_id"]]
        ptid = et._get_product_tid(b["type_id"], r, itens) or 0
        produtos[b["type_id"]] = ptid
        if ptid:
            tids.add(ptid)
    precos = _precos(sorted(tids))
    nomes = _nomes(list(produtos.keys()) + list(produtos.values()))

    linhas = []
    for b in bps:
        bp_tid = b["type_id"]
        r = receitas[bp_tid]
        mats = r.get("materials") or []
        prod_tid = produtos.get(bp_tid) or 0
        nome = (nomes.get(bp_tid) or str(bp_tid)).replace(" Blueprint", "")
        if not mats:
            avisos.append(f"{nome}: sem receita de manufatura "
                          f"({r.get('erro') or 'atividade não é fabricação'})")
            continue
        sem_preco = [m["type_id"] for m in mats if not precos.get(m["type_id"], {}).get("sell_min")]
        material = [{"type_id": m["type_id"], "quantity": m["quantity"],
                     "unit_price": precos.get(m["type_id"], {}).get("sell_min", 0.0)}
                    for m in mats]
        eh_bpo = b.get("quantity") == -1
        runs = max(1, int(b.get("runs") or 1)) if not eh_bpo else p["runs_bpo"]
        res = et.calculate_industry_cost(
            materials=material,
            product_qty=max(1, int(r.get("qty_per_run") or 1)),
            facility_tax=p["taxa"] / 100.0,
            system_cost_index=sci,
            adjusted_prices=adj,
            me_level=int(b.get("material_efficiency") or 0),
            runs=runs,
            structure_mat_bonus=p["bmat"] / 100.0,
            structure_job_bonus=p["bjob"] / 100.0,
            alpha_clone_tax=ALPHA_CLONE_TAX if p["alpha"] else 0.0,
        )
        mercado = precos.get(prod_tid, {})
        venda = mercado.get("buy_max", 0.0)
        custo_un = res["cost_per_unit"]
        lucro_un = venda * (1 - p["taxa_venda"] / 100.0) - custo_un if venda else 0.0
        unidades = res.get("product_qty_total") or 0
        piso_un = _piso_un(custo_un, p)
        sell_min = mercado.get("sell_min", 0.0)
        linhas.append({
            "bp_tid": bp_tid,
            "bp_name": nome,
            "prod_tid": prod_tid,
            "prod_name": nomes.get(prod_tid, "") if prod_tid else "",
            "tipo": "BPO" if eh_bpo else "BPC",
            "me": int(b.get("material_efficiency") or 0),
            "te": int(b.get("time_efficiency") or 0),
            "runs": runs,
            "qty_run": res.get("product_qty_total") or 0,
            "local": _local_nome(int(b.get("location_id") or 0), cid),
            "custo_un": round(custo_un, 2),
            "custo_lote": round(res["total_cost"], 2),
            "piso_un": piso_un,
            "piso_lote": piso_un * unidades,
            "abaixo_piso": bool(sell_min) and sell_min < piso_un,
            "venda": round(sell_min, 2),
            "compra": round(venda, 2),
            "lucro_un": round(lucro_un, 2),
            "lucro_lote": round(lucro_un * unidades, 2),
            "roi_pct": round(100 * lucro_un / custo_un, 1) if custo_un else None,
            "sem_preco": len(sem_preco),
        })
    # Cópias idênticas (mesmo type_id, ME e runs) viram uma linha com contador —
    # ele tem 2× Medium Hyperspatial ME0 no hangar e duas linhas iguais parecem
    # bug de duplicação, não acervo.
    agrupado = {}
    for linha in linhas:
        chave = (linha["bp_tid"], linha["me"], linha["runs"])
        if chave in agrupado:
            agrupado[chave]["copias"] += 1
        else:
            linha["copias"] = 1
            agrupado[chave] = linha
    linhas = list(agrupado.values())
    linhas.sort(key=lambda x: -(x["lucro_lote"] or 0))
    return {
        "personagem": {"id": cid, "nome": dict((c["id"], c["nome"]) for c in _personagens())
                       .get(cid, str(cid))},
        "itens": linhas,
        "avisos": avisos,
        "params": {"sistema": p["sistema"], "sci": round(sci * 100, 3),
                   "taxa": p["taxa"], "bmat": p["bmat"], "bjob": p["bjob"],
                   "alpha": p["alpha"], "taxa_venda": p["taxa_venda"],
                   "margem": p["margem"], "runs_bpo": p["runs_bpo"]},
        "gerado": time.strftime("%d/%m %H:%M:%S"),
    }


def _ativos(cid: int) -> list:
    """Assets do personagem, paginados (a ESI devolve no máximo 1000 por página)."""
    with _lock:
        item = _ativos_cache.get(cid)
        if item and time.time() - item[0] < TTL_ATIVOS:
            return item[1]
    dados, pagina = [], 1
    while pagina <= 20:
        lote = _esi_auth(f"/characters/{cid}/assets/?page={pagina}", cid)
        dados.extend(lote)
        if len(lote) < 1000:
            break
        pagina += 1
    with _lock:
        _ativos_cache[cid] = (time.time(), dados)
    return dados


def _estoque(cid: int, p: dict) -> dict:
    """Hangar do personagem item a item, com o piso vindo do blueprint de cada um.

    Receita sai do cache de blueprints e do índice SDE local — os dois sem rede.
    O fallback do `fetch_blueprint_materials` (Fuzzwork) NÃO entra aqui: dos 211
    itens manufaturáveis do Big Marc L, 148 são variantes sem blueprint (Compact,
    Scoped, Enduring…) e cada tentativa custava ~0,6 s, levando a rota a 88 s.
    """
    ativos = _ativos(cid)
    indices = _indices()
    sci = indices.get(p["sistema"], {}).get("manufacturing")
    if sci is None:
        raise ValueError("Sistema sem índice de manufatura na ESI.")
    if p["sci"] not in (None, ""):
        sci = float(p["sci"]) / 100.0

    grupos, montadas = {}, 0
    for a in ativos:
        if a.get("is_singleton"):
            montadas += 1          # nave montada não volta ao mercado como unidade
            continue
        qtd = int(a.get("quantity") or 0)
        if qtd <= 0:               # BPO vem com quantity -1
            continue
        tid = int(a.get("type_id") or 0)
        if not tid:
            continue
        g = grupos.setdefault(tid, {"total": 0, "jita": 0, "fabrica": 0, "fora": 0})
        g["total"] += qtd
        loc = int(a.get("location_id") or 0)
        if loc == JITA_4_4:
            g["jita"] += qtd
        elif loc == OUTUNI:
            g["fabrica"] += qtd
        else:
            g["fora"] += qtd

    itens = _itens()
    _nomes(list(grupos))
    nomes = {t: (itens.get(t, {}).get("name") or str(t)) for t in grupos}
    categorias = {t: (itens.get(t, {}).get("category_name") or "") for t in grupos}
    # Blueprint não é item de venda: BPO/BPC entram como asset e, se passassem,
    # a receita do próprio blueprint apareceria como se fosse produto.
    for t in [t for t in grupos
              if categorias[t] == "Blueprint" or nomes[t].endswith(" Blueprint")]:
        grupos.pop(t, None)

    me_por_bp = {}
    for b in _blueprints(cid):
        bp = int(b["type_id"])
        me_por_bp[bp] = max(me_por_bp.get(bp, 0), int(b.get("material_efficiency") or 0))

    receitas = {}
    for t in grupos:
        if categorias.get(t) not in CATEGORIAS_MANUFATURAVEIS:
            continue
        r = et._bp_cache_get(t, 1) or et._sde_lookup(t, 1)
        if r and r.get("materials"):
            receitas[t] = r

    tids_preco = set(grupos)
    for r in receitas.values():
        tids_preco.update(m["type_id"] for m in r["materials"])
    precos = _precos(sorted(tids_preco))
    adj = _adj_prices()

    linhas = []
    for tid, g in grupos.items():
        r = receitas.get(tid)
        custo_un = piso = None
        me, me_origem = 0, "sem receita"
        if r:
            bp_tid = int(r.get("bp_tid") or 0)
            me = me_por_bp.get(bp_tid, 0)
            me_origem = "blueprint do personagem" if bp_tid in me_por_bp else "ME0 (sem blueprint)"
            material = [{"type_id": m["type_id"], "quantity": m["quantity"],
                         "unit_price": precos.get(m["type_id"], {}).get("sell_min", 0.0)}
                        for m in r["materials"]]
            res = et.calculate_industry_cost(
                materials=material,
                product_qty=max(1, int(r.get("qty_per_run") or 1)),
                facility_tax=p["taxa"] / 100.0,
                system_cost_index=sci,
                adjusted_prices=adj,
                me_level=me,
                runs=1,
                structure_mat_bonus=p["bmat"] / 100.0,
                structure_job_bonus=p["bjob"] / 100.0,
                alpha_clone_tax=ALPHA_CLONE_TAX if p["alpha"] else 0.0,
            )
            custo_un = res["cost_per_unit"]
            piso = _piso_un(custo_un, p)

        mercado = precos.get(tid, {})
        venda = mercado.get("sell_min", 0.0)
        compra = mercado.get("buy_max", 0.0)
        lucro = (compra * (1 - p["taxa_venda"] / 100.0) - custo_un
                 if custo_un and compra else None)
        linhas.append({
            "prod_tid": tid,
            "prod_name": nomes.get(tid, str(tid)),
            "categoria": categorias.get(tid) or "",
            "qtd": g["total"],
            "qtd_jita": g["jita"],
            "qtd_fabrica": g["fabrica"],
            "qtd_fora": g["fora"],
            "me": me if r else None,
            "me_origem": me_origem,
            "custo_un": round(custo_un, 2) if custo_un else None,
            "piso_un": piso or None,
            "venda": round(venda, 2),
            "compra": round(compra, 2),
            "abaixo_piso": bool(venda and piso and venda < piso),
            "lucro_un": round(lucro, 2) if lucro is not None else None,
            "roi_pct": round(100 * lucro / custo_un, 1)
                       if (lucro is not None and custo_un) else None,
            "valor": round(g["total"] * (piso or venda or compra or 0)),
            "tem_receita": bool(r),
        })

    linhas.sort(key=lambda x: (not x["tem_receita"], -(x["valor"] or 0)))
    return {
        "personagem": {"id": cid, "nome": dict((c["id"], c["nome"]) for c in _personagens())
                       .get(cid, str(cid))},
        "itens": linhas,
        "resumo": {
            "tipos": len(linhas),
            "unidades": sum(x["qtd"] for x in linhas),
            "jita": sum(x["qtd_jita"] for x in linhas),
            "fabrica": sum(x["qtd_fabrica"] for x in linhas),
            "fora": sum(x["qtd_fora"] for x in linhas),
            "naves_montadas": montadas,
            "sem_receita": sum(1 for x in linhas if not x["tem_receita"]),
        },
        "params": {"sistema": p["sistema"], "sci": round(sci * 100, 3),
                   "taxa": p["taxa"], "bmat": p["bmat"], "bjob": p["bjob"],
                   "alpha": p["alpha"], "taxa_venda": p["taxa_venda"],
                   "margem": p["margem"]},
        "gerado": time.strftime("%d/%m %H:%M:%S"),
    }


DIR_DADOS = os.path.expanduser("~/.local/share/evetrade")
ARQ_USO = os.path.join(DIR_DADOS, "industria_uso.json")
_lock_uso = threading.RLock()


def _uso_ler() -> dict:
    with _lock_uso:
        try:
            with open(ARQ_USO, encoding="utf-8") as f:
                dados = json.load(f)
        except (OSError, ValueError):
            dados = {}
        dados.setdefault("uso", {})
        dados.setdefault("nomes", {})
        dados.setdefault("favoritos", [])
        return dados


def _uso_gravar(dados: dict) -> None:
    os.makedirs(DIR_DADOS, exist_ok=True)
    tmp = ARQ_USO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ARQ_USO)


def _registrar_uso(tid: int, nome: str) -> None:
    with _lock_uso:
        dados = _uso_ler()
        chave = str(int(tid))
        dados["uso"][chave] = int(dados["uso"].get(chave, 0)) + 1
        if nome:
            dados["nomes"][chave] = nome
        _uso_gravar(dados)


def _alternar_favorito(tid: int, nome: str | None) -> dict:
    with _lock_uso:
        dados = _uso_ler()
        chave = str(int(tid))
        if chave in dados["favoritos"]:
            dados["favoritos"].remove(chave)
        else:
            dados["favoritos"].append(chave)
        dados["nomes"].setdefault(chave, nome or chave)
        if nome:
            dados["nomes"][chave] = nome
        _uso_gravar(dados)
        return dados


def _listar_uso(limite: int = 10) -> dict:
    dados = _uso_ler()
    nomes = dados["nomes"]

    def item(chave: str) -> dict:
        return {"tid": int(chave), "nome": nomes.get(chave, chave),
                "usos": int(dados["uso"].get(chave, 0))}

    favoritos = [item(c) for c in dados["favoritos"] if c.isdigit()]
    vistos = {i["tid"] for i in favoritos}
    ordenado = sorted(
        (c for c in dados["uso"] if c.isdigit()),
        key=lambda c: (-int(dados["uso"][c]), c),
    )
    top = [item(c) for c in ordenado if int(c) not in vistos][:limite]
    return {"favoritos": favoritos, "top": top}


def _cached(chave: str, ttl: float, fn):
    """Cache simples com TTL por chave (processo único, trancado)."""
    agora = time.time()
    with _lock:
        item = _cache.get(chave)
        if item and agora - item[0] < ttl:
            return item[1]
    valor = fn()
    with _lock:
        _cache[chave] = (agora, valor)
    return valor


def _indices(ttl: float = 3600) -> dict:
    return _cached("indices", ttl, et.fetch_industry_indices) or {}


def _adj_prices(ttl: float = 3600) -> dict:
    return _cached("adj", ttl, et.fetch_adjusted_prices) or {}


def _itens() -> dict:
    global _item_cache
    if not _item_cache:
        _item_cache = et.load_item_cache() or {}
    return _item_cache


def _nome(tid: int) -> str:
    ic = _itens()
    et._ensure_names([tid], ic)
    return ic.get(tid, {}).get("name", str(tid))


def _nomes(tids) -> dict:
    """Nome de vários type_ids de uma vez — o cache de itens só é preenchido por id."""
    ic = _itens()
    alvo = {t for t in tids if t}
    faltando = [t for t in alvo if not ic.get(t, {}).get("name")]
    if faltando:
        et._ensure_names(faltando, ic)
    return {t: (ic.get(t, {}).get("name") or str(t)) for t in alvo}


def _blueprint(tid: int, region_id: int, contar_uso: bool = False) -> dict:
    bp = et.fetch_blueprint_materials(tid)
    if not bp.get("materials"):
        raise ValueError(
            f"Sem materiais para o type_id {tid}. Use o ID do blueprint ou do "
            f"produto (ex.: 691 = Rifter Blueprint, 587 = Rifter)."
        )
    adj = _adj_prices()
    precos = et.fetch_material_prices_bulk([m["type_id"] for m in bp["materials"]],
                                           region_id, station_id=ESTACAO_MERCADO)
    materiais = []
    for m in bp["materials"]:
        tid_mat = m["type_id"]
        preco = precos.get(tid_mat, {}).get("sell_min", 0.0)
        materiais.append({
            "type_id": tid_mat,
            "name": _nome(tid_mat),
            "quantity": m["quantity"],
            "unit_price": round(preco, 2),
            "adjusted_price": round(adj.get(tid_mat, 0.0), 2),
        })
    bp_tid = bp.get("bp_tid") or tid
    prod_tid = et._get_product_tid(bp_tid, bp, _itens()) or 0
    bp_nome = _nome(bp_tid)
    if contar_uso:
        _registrar_uso(tid, bp_nome)
    return {
        "bp_tid": bp_tid,
        "prod_tid": prod_tid,
        "bp_name": bp_nome,
        "product_name": _nome(prod_tid) if prod_tid else "",
        "qty_per_run": bp.get("qty_per_run", 1),
        "source": bp.get("source", ""),
        "materials": materiais,
    }


def _calc(payload: dict) -> dict:
    materiais = [
        {
            "type_id": int(m["type_id"]),
            "quantity": int(m["quantity"]),
            "unit_price": float(m.get("unit_price") or 0.0),
        }
        for m in payload.get("materials", [])
    ]
    if not materiais:
        raise ValueError("Nenhum material informado.")

    indices = _indices()
    sci = indices.get(int(payload.get("system_id") or 30000142), {}).get("manufacturing")
    if sci is None:
        raise ValueError("Sistema sem índice de manufatura na ESI.")
    if payload.get("system_cost_index") not in (None, ""):
        sci = float(payload["system_cost_index"]) / 100.0

    res = et.calculate_industry_cost(
        materials=materiais,
        product_qty=int(payload.get("product_qty") or 1),
        facility_tax=float(payload.get("facility_tax") or 0) / 100.0,
        system_cost_index=sci,
        adjusted_prices=_adj_prices(),
        me_level=int(payload.get("me_level") or 0),
        runs=max(1, int(payload.get("runs") or 1)),
        structure_mat_bonus=float(payload.get("structure_mat_bonus") or 0) / 100.0,
        structure_job_bonus=float(payload.get("structure_job_bonus") or 0) / 100.0,
        alpha_clone_tax=ALPHA_CLONE_TAX if payload.get("alpha_clone") else 0.0,
    )

    prod_tid = int(payload.get("prod_tid") or 0)
    region_id = int(payload.get("region_id") or REGIAO_MERCADO)
    if prod_tid:
        mercado = et.fetch_live_price(region_id, prod_tid,
                                      station_id=ESTACAO_MERCADO) or {}
        res["market"] = {
            "sell_min": mercado.get("sell_min", 0),
            "buy_max": mercado.get("buy_max", 0),
            "profit_unit": round(mercado.get("buy_max", 0) - res["cost_per_unit"], 2),
            "roi_pct": round(
                (mercado.get("buy_max", 0) - res["cost_per_unit"])
                / res["cost_per_unit"] * 100, 2
            ) if res["cost_per_unit"] else None,
        }
        res["market"]["profit_total"] = round(
            res["market"]["profit_unit"] * res.get("product_qty_total", 0), 2
        )
    for linha in res["materials"]:
        linha["name"] = _nome(linha["type_id"])
    return res


class Handler(BaseHTTPRequestHandler):
    server_version = "EveTradeIndustry/1.0"

    def log_message(self, format, *args):  # log enxuto
        sys.stderr.write(f"{self.address_string()} - {format % args}\n")

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, dados: dict):
        self._send(code, json.dumps(dados, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_GET(self):
        url = urlparse(self.path)
        try:
            if url.path in ("/", "/index.html"):
                with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                       "industry.html"), "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
            elif url.path == "/api/meta":
                self._json(200, {
                    "regions": [{"id": REGIAO_MERCADO, "name": "Jita 4-4 · The Forge"}],
                    "systems": [{"name": n, "id": i} for n, i in HUB_SISTEMAS],
                    "station": {"id": ESTACAO_MERCADO, "name": "Jita 4-4"},
                    "personagens": _personagens(),
                })
            elif url.path == "/api/personagens":
                lista = _personagens()
                for c in lista:
                    try:
                        c["bps"] = len(_blueprints(c["id"]))
                    except Exception as exc:
                        c["bps"] = None
                        c["erro"] = str(exc)
                self._json(200, {"personagens": lista})
            elif url.path == "/api/lote":
                q = parse_qs(url.query)
                cid = int(q.get("char", ["0"])[0] or 0)
                if cid <= 0:
                    raise ValueError("Informe o personagem (char=<character_id>).")
                self._json(200, _lote(cid, _params(q)))
            elif url.path == "/api/estoque":
                q = parse_qs(url.query)
                cid = int(q.get("char", ["0"])[0] or 0)
                if cid <= 0:
                    raise ValueError("Informe o personagem (char=<character_id>).")
                self._json(200, _estoque(cid, _params(q)))
            elif url.path == "/api/blueprint":
                q = parse_qs(url.query)
                tid = int(q.get("tid", ["0"])[0])
                region_id = int(q.get("region", ["10000002"])[0])
                contar = q.get("uso", ["0"])[0] == "1"
                if tid <= 0:
                    raise ValueError("Informe o type_id do blueprint ou do produto.")
                self._json(200, _blueprint(tid, region_id, contar))
            elif url.path == "/api/uso":
                self._json(200, _listar_uso())
            else:
                self._json(404, {"erro": "rota não encontrada"})
        except ValueError as exc:
            self._json(400, {"erro": str(exc)})
        except Exception as exc:
            traceback.print_exc()
            self._json(500, {"erro": f"falha interna: {exc}"})

    def do_POST(self):
        url = urlparse(self.path)
        if url.path not in ("/api/calc", "/api/favorito"):
            self._json(404, {"erro": "rota não encontrada"})
            return
        try:
            tamanho = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(tamanho) or b"{}")
            if url.path == "/api/favorito":
                tid = int(payload.get("tid") or 0)
                if tid <= 0:
                    raise ValueError("Informe o type_id para favoritar.")
                nome = str(payload.get("nome") or "").strip() or None
                dados = _alternar_favorito(tid, nome)
                self._json(200, {
                    "favorito": str(tid) in dados["favoritos"],
                    **_listar_uso(),
                })
            else:
                self._json(200, _calc(payload))
        except ValueError as exc:
            self._json(400, {"erro": str(exc)})
        except Exception as exc:
            traceback.print_exc()
            self._json(500, {"erro": f"falha interna: {exc}"})


def _aquecer() -> None:
    """Aquece índices, preços ajustados, itens e o lote de cada personagem.

    A primeira abertura da página pagava ~7 s de ESI (índices 1,6 s + preços
    ajustados 2,5 s + preços dos materiais). Em thread de fundo: se a rede
    falhar, a página carrega igual, só devagar.
    """
    try:
        _itens(), _indices(), _adj_prices()
        for c in _personagens():
            try:
                _lote(c["id"], _params({}))
            except Exception:
                continue
            try:
                _estoque(c["id"], _params({}))
            except Exception:
                continue
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8009)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"servindo em http://{args.host}:{args.port}", flush=True)
    threading.Thread(target=_aquecer, daemon=True).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
