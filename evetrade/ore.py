"""Camada de dados do scanner de cinturão: catálogo SDE e livros de compra ESI.

O motor de valoração (``evetrade.core.belt``) é puro: ele precisa receber o
catálogo de minérios e as ordens de compra já prontos. Este módulo é a única
parte que toca disco e rede, concentrando tudo em stdlib (sem Tkinter, sem
``requests``) para poder ser reutilizado por CLI, testes e pela aba da UI.

Decisões principais:

  - O catálogo sai de um dump CSV do Fuzzwork (SDE), que é baixado só quando
    falta ou está velho; os CSVs do app (``eve_data``) já servem de cache.
  - O livro de compra é o de Jita 4-4; a ESI devolve ordens da região inteira,
    então filtramos ``location_id`` e agregamos ``volume_remain`` por preço.
  - O cache em memória tem TTL curto (300 s): ordens mudam rápido, mas o
    usuário costuma reavaliar o mesmo survey várias vezes seguidas.
"""

import csv
import json
import os
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from evetrade.core.belt import (
    BASE_YIELDS,
    compute_belt,
    parse_survey,
    reprocess_yield,
    walk_buy_book,
)

__all__ = [
    "BASE_YIELDS",
    "DEFAULT_PARAMS",
    "ESTACAO_JITA_444",
    "REGIAO_JITA",
    "ROOT",
    "SDE_BASE",
    "SDE_DIR",
    "SDE_FILES",
    "UA",
    "analyze_text",
    "compute_belt",
    "ensure_sde_files",
    "fetch_buy_books",
    "load_catalog",
    "parse_survey",
    "reprocess_yield",
    "walk_buy_book",
]

ROOT = Path(__file__).resolve().parents[1]
SDE_DIR = ROOT / "eve_data"
SDE_BASE = "https://www.fuzzwork.co.uk/dump/latest/csv/"
REGIAO_JITA = 10000002
ESTACAO_JITA_444 = 60003760
UA = "evetrade-belt/1.0 (mvmlima@hotmail.com)"
DEFAULT_PARAMS = {
    "base_yield": 0.50,
    "reprocessing": 5,
    "efficiency": 4,
    "ore_skill": 0,
    "implant": 0.0,
    "refine_tax": 0.05,
    "sales_tax": 0.03375,
}

SDE_FILES = ("invTypes.csv", "invGroups.csv", "invCategories.csv", "invTypeMaterials.csv")

_CATALOG_CACHE: dict[str, dict] = {}
_CATALOG_LOCK = threading.Lock()
_BOOK_CACHE: dict[tuple[int, int, int], tuple[float, list]] = {}
_BOOK_LOCK = threading.Lock()


def _http_get(url, timeout=30):
    """GET simples com User-Agent identificado; devolve (bytes, headers minúsculos).

    Centralizar aqui facilita substituir a rede por um fake nos testes e
    garante que toda chamada (SDE e ESI) envie o mesmo User-Agent.
    """
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
        headers = {str(k).lower(): v for k, v in resp.headers.items()}
    return body, headers


def ensure_sde_files(data_dir=None, max_age_days=30):
    """Garante os quatro CSVs do SDE em `data_dir`, baixando os ausentes/velhos.

    O Fuzzwork publica o dump com BOM utf-8; guardamos os bytes como vieram e
    quem lê usa ``utf-8-sig``. A escrita é atômica (arquivo ``.part`` + replace)
    para não deixar CSV truncado se o download cair no meio.
    """
    base = Path(data_dir) if data_dir is not None else SDE_DIR
    base.mkdir(parents=True, exist_ok=True)
    limit = float(max_age_days) * 86400
    now = time.time()
    paths = {}
    for name in SDE_FILES:
        path = base / name
        fresh = path.exists() and (now - path.stat().st_mtime) <= limit
        if not fresh:
            try:
                body, _ = _http_get(SDE_BASE + name)
            except Exception:
                # Sem rede: um CSV vencido ainda é utilizável. Só é erro fatal
                # quando o arquivo não existe — aí não há como montar o catálogo.
                if path.exists():
                    paths[name] = path
                    continue
                raise
            part = path.with_name(path.name + ".part")
            try:
                part.write_bytes(body)
                os.replace(part, path)
            except Exception:
                part.unlink(missing_ok=True)
                raise
        paths[name] = path
    return paths


def _read_csv(path):
    """Itera as linhas de um CSV do SDE como dicts, aceitando o BOM do dump.

    É um gerador para que o invTypes (~20 MB) não precise ser materializado
    inteiro na memória de uma vez.
    """
    with open(path, encoding="utf-8-sig", newline="") as fh:
        yield from csv.DictReader(fh)


def load_catalog(data_dir=None):
    """Monta o catálogo de minérios a partir dos CSVs do SDE.

    Universo: tipos publicados da categoria ``Asteroid`` fora do grupo ``Ice``,
    sem os tipos comprimidos/blueprints e só os que têm receita de refino em
    ``invTypeMaterials`` (minério sem receita não gera valor). A versão
    comprimida é procurada no mesmo grupo pelo nome ``Compressed <nome>``.
    O resultado fica em cache por caminho de diretório.
    """
    base = Path(data_dir) if data_dir is not None else SDE_DIR
    key = str(base.resolve())
    with _CATALOG_LOCK:
        cached = _CATALOG_CACHE.get(key)
    if cached is not None:
        return cached

    paths = ensure_sde_files(base)

    categorias_asteroide = {
        row["categoryID"]
        for row in _read_csv(paths["invCategories.csv"])
        if row.get("categoryName") == "Asteroid"
    }

    grupos = {}
    grupos_asteroide = set()
    for row in _read_csv(paths["invGroups.csv"]):
        gid = row["groupID"]
        nome = row.get("groupName", "")
        grupos[gid] = nome
        if row.get("categoryID") in categorias_asteroide and nome.strip() != "Ice":
            grupos_asteroide.add(gid)

    materiais = {}
    for row in _read_csv(paths["invTypeMaterials.csv"]):
        tid = row.get("typeID")
        mtid = row.get("materialTypeID")
        if not tid or not mtid:
            continue
        qty = int(row.get("quantity") or 0)
        if qty > 0:
            materiais.setdefault(tid, {})[int(mtid)] = qty

    # Uma única passada em invTypes: nomes de todos os tipos (minerais incluídos),
    # candidatos a minério e índice dos tipos comprimidos publicados por grupo.
    type_names = {}
    candidatos = []
    compressed_index = {}
    for row in _read_csv(paths["invTypes.csv"]):
        tid = int(row["typeID"])
        nome = row.get("typeName", "")
        gid = row.get("groupID", "")
        type_names[tid] = nome
        if row.get("published") != "1" or gid not in grupos_asteroide:
            continue
        if nome.startswith("Compressed "):
            compressed_index[(gid, nome)] = (tid, float(row.get("volume") or 0.0))
        elif not nome.startswith("Batch Compressed "):
            candidatos.append((tid, nome, gid, row))

    ores = {}
    name_to_tid = {}
    names = {}
    minerais_usados = set()
    for tid, nome, gid, row in candidatos:
        if "Blueprint" in nome:
            continue
        receita = materiais.get(str(tid))
        if not receita:
            continue
        comp = compressed_index.get((gid, "Compressed " + nome))
        ores[tid] = {
            "type_id": tid,
            "name": nome,
            "volume": float(row.get("volume") or 0.0),
            "portion_size": int(row.get("portionSize") or 1),
            "group_name": grupos.get(gid, ""),
            "materials": dict(receita),
            "compressed_tid": comp[0] if comp else None,
            "compressed_volume": comp[1] if comp else None,
        }
        name_to_tid[nome.lower()] = tid
        names[tid] = nome
        if comp:
            names[comp[0]] = "Compressed " + nome
        minerais_usados.update(receita)

    for mtid in minerais_usados:
        names[mtid] = type_names.get(mtid, str(mtid))

    catalog = {"ores": ores, "name_to_tid": name_to_tid, "names": names}
    with _CATALOG_LOCK:
        _CATALOG_CACHE[key] = catalog
    return catalog


def _fetch_buy_book(type_id, region_id, station_id):
    """Baixa todas as páginas de ordens de compra de um tipo e filtra a estação.

    Agrega ``volume_remain`` por preço (várias ordens no mesmo preço viram uma
    linha só na escada de compra) e devolve ordenado por preço decrescente.
    """
    agregado = {}
    page = 1
    pages = 1
    while page <= pages:
        url = (
            f"https://esi.evetech.net/latest/markets/{region_id}/orders/"
            f"?order_type=buy&type_id={type_id}&page={page}"
        )
        body, headers = _http_get(url)
        if page == 1:
            try:
                pages = max(1, int(headers.get("x-pages", 1)))
            except (TypeError, ValueError):
                pages = 1
        ordens = json.loads(body)
        for ordem in ordens:
            if int(ordem.get("location_id", 0)) != int(station_id):
                continue
            preco = float(ordem["price"])
            volume = int(ordem.get("volume_remain", 0))
            agregado[preco] = agregado.get(preco, 0) + volume
        page += 1
    return sorted(agregado.items(), key=lambda item: item[0], reverse=True)


def fetch_buy_books(type_ids, region_id=REGIAO_JITA, station_id=ESTACAO_JITA_444,
                    ttl=300, max_workers=8):
    """Busca os livros de compra de vários tipos, em paralelo e com cache TTL.

    Tipos sem ordens na estação viram ``books[tid] = []`` (ausência de preço
    não é falha de rede). Falha de rede/HTTP fica em ``errors[tid]`` e o tipo
    não entra em ``books``, para o motor distinguir "sem ordem" de "sem dado".
    """
    agora = time.time()
    books = {}
    errors = {}
    pendentes = []
    with _BOOK_LOCK:
        for tid in dict.fromkeys(int(t) for t in type_ids):
            chave = (int(region_id), int(station_id), tid)
            hit = _BOOK_CACHE.get(chave)
            if hit is not None and ttl > 0 and (agora - hit[0]) < ttl:
                books[tid] = list(hit[1])
            else:
                pendentes.append(tid)

    if pendentes:
        workers = max(1, min(int(max_workers), len(pendentes)))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futuros = {
                ex.submit(_fetch_buy_book, tid, int(region_id), int(station_id)): tid
                for tid in pendentes
            }
            for futuro in as_completed(futuros):
                tid = futuros[futuro]
                try:
                    niveis = futuro.result()
                except Exception as exc:
                    errors[tid] = str(exc) or exc.__class__.__name__
                else:
                    books[tid] = niveis
                    with _BOOK_LOCK:
                        _BOOK_CACHE[(int(region_id), int(station_id), tid)] = (
                            time.time(),
                            list(niveis),
                        )

    return {"books": books, "errors": errors, "fetched_at": time.time()}


def analyze_text(text, params=None, data_dir=None, region_id=REGIAO_JITA,
                 station_id=ESTACAO_JITA_444, ttl=300):
    """Amarra catálogo, parser do survey, livros de compra e cálculo do cinturão.

    Só os tipos efetivamente necessários são consultados na ESI: minerais das
    receitas dos minérios do survey e a versão comprimida de cada um.
    """
    catalog = load_catalog(data_dir)
    parsed = parse_survey(text, catalog)

    tids = set()
    for line in parsed.get("lines", []):
        ore = catalog["ores"].get(line["type_id"])
        if ore is None:
            continue
        tids.update(int(mtid) for mtid in ore.get("materials", {}))
        if ore.get("compressed_tid") is not None:
            tids.add(int(ore["compressed_tid"]))

    books_res = fetch_buy_books(
        sorted(tids), region_id=region_id, station_id=station_id, ttl=ttl
    )
    if books_res.get("errors"):
        # Falha de rede na ESI costuma ser transitória: reconsulta só os tipos
        # que falharam, sem cache. Sem isso um timeout derruba a rota de um
        # mineral inteiro e o valor do cinturão sai subestimado sem avisar.
        retry = fetch_buy_books(
            sorted(books_res["errors"]), region_id=region_id, station_id=station_id, ttl=0
        )
        livros_re = retry.get("books") or {}
        books_res["books"].update(livros_re)
        restantes = dict(books_res["errors"])
        for tid in livros_re:
            restantes.pop(tid, None)
        for tid, msg in (retry.get("errors") or {}).items():
            if tid not in livros_re:
                restantes[tid] = msg
        books_res["errors"] = restantes
        books_res["fetched_at"] = retry.get("fetched_at", books_res["fetched_at"])
    parametros = {**DEFAULT_PARAMS, **(params or {})}
    resultado = compute_belt(parsed["lines"], catalog, books_res["books"], parametros)
    resultado["ignored"] = parsed.get("ignored", [])
    resultado["errors"] = books_res["errors"]
    resultado["fetched_at"] = books_res["fetched_at"]
    resultado["station_id"] = station_id
    return resultado
