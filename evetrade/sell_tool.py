"""Camada de dados do SELLING TOOL (réplica do 3.SELLING TOOL da planilha).

O motor puro está em ``evetrade.core.sell_tool``; aqui ficam apenas as coisas
que dependem de arquivo e rede: tokens ESI do personagem, assets, o livro de
venda por tipo na estação e os nomes dos itens no SDE local. Tudo em stdlib
(``urllib``) — dá para usar do CLI, da aba da UI e dos testes.

Decisões que importam:

  - O menor preço de venda sai do endpoint público da região, filtrado por
    ``location_id == estação``. O livro da região mistura estações e citadel:
    sem o filtro, o preço de uma ordem que o personagem não atraca vira
    "menor sell".
  - Em estrutura (``station_id >= 10^12``) o livro é o da própria estrutura
    (``/markets/structures/{id}/``, que só aceita ``page`` — não ``type_id``):
    é baixado UMA vez e paginado por ``X-Pages``, depois filtrado localmente.
  - O refresh token do SSO pode rotacionar. Quando rotaciona, é gravado de
    volta no arquivo de tokens (``realpath`` + tmp 0600 + ``os.replace``),
    senão a cadeia quebra para os crons e para a outra máquina.
  - Cache de preço em memória com TTL curto (300 s): ordem de mercado muda
    rápido e o usuário costuma repetir a análise em seguida.
"""

from __future__ import annotations

import csv
import json
import os
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from evetrade.core.sell_tool import (
    assets_at_station,
    min_sell_at_station,
    sell_plan,
)
from evetrade.ore import ensure_sde_files

__all__ = [
    "DEFAULT_TOKENS",
    "ESI",
    "UA",
    "access_token",
    "analyze",
    "fetch_assets",
    "fetch_min_sell",
    "ler_ordens_csv",
    "limpar_cache",
    "nomes_dos_tipos",
    "personagens",
]

ROOT = Path(__file__).resolve().parents[1]
SDE_DIR = ROOT / "eve_data"
ESI = "https://esi.evetech.net/latest"
TOKEN_URL = "https://login.eveonline.com/v2/oauth/token"
UA = "evetrade-selling/1.0 (mvmlima@hotmail.com)"
DEFAULT_TOKENS = Path(os.environ.get("EVE_TOKENS", Path.home() / ".hermes/.secrets/eve_esi.json"))

TTL_PRECO = 300      # segundos; menor sell na estação
TTL_ASSETS = 300
HTTP_TENTATIVAS = 3
HTTP_ESPERA_MAX = 10.0

_cache_min_sell: dict[tuple[int, int, int], tuple[float, float | None]] = {}
_cache_estrutura: dict[int, tuple[float, list]] = {}
_cache_assets: dict[int, tuple[float, list]] = {}
_cache_nomes: dict[str, dict[int, str]] = {}
_cache_tokens: dict[tuple[str, str], tuple[str, float]] = {}
_lock = threading.Lock()


def _http_get_json(url: str, token: str | None = None, timeout: int = 30):
    """GET que devolve (json, headers em minúsculas), com retry curto.

    420/429 e 5xx são transitórios: espera (Retry-After, se vier, limitado a
    10 s) e repete. Esgotadas as tentativas, levanta o último erro.
    """
    headers = {"User-Agent": UA}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    ultimo = None
    for tentativa in range(HTTP_TENTATIVAS):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.load(resp)
                hdrs = {str(k).lower(): v for k, v in resp.headers.items()}
            return data, hdrs
        except urllib.error.HTTPError as exc:
            ultimo = exc
            if exc.code not in (420, 429, 500, 502, 503, 504) or tentativa == HTTP_TENTATIVAS - 1:
                raise
            espera = HTTP_ESPERA_MAX
            try:
                espera = min(float(exc.headers.get("Retry-After") or 2 ** (tentativa + 1)),
                             HTTP_ESPERA_MAX)
            except (TypeError, ValueError):
                pass
            time.sleep(max(0.5, espera))
    raise ultimo  # pragma: no cover — o laço sempre sai por return ou raise


def personagens(tokens_path: Path | str = DEFAULT_TOKENS) -> list[dict]:
    """Personagens com refresh token no arquivo (``[{"id", "nome"}]``).

    Cada entrada é validada por si: um registro torto (chave não numérica,
    valor que não é dict) é ignorado em vez de derrubar o arquivo inteiro,
    que é compartilhado com os crons.
    """
    try:
        with open(tokens_path, encoding="utf-8") as fh:
            store = json.load(fh)
    except (OSError, ValueError):
        return []
    if not isinstance(store, dict):
        return []
    out = []
    for cid, rec in store.items():
        if not isinstance(rec, dict) or not rec.get("refresh_token"):
            continue
        try:
            char_id = int(cid)
        except (TypeError, ValueError):
            continue
        out.append({"id": char_id, "nome": rec.get("nome") or str(cid)})
    return out


def _gravar_refresh(path: Path, char_id: str, novo: str) -> None:
    """Troca só o refresh_token do personagem, preservando o resto do arquivo.

    O temporário nasce com permissão 600 (``mkstemp``) no mesmo diretório, para
    a troca ser atômica e o segredo não ficar legível nem um instante.

    Se a gravação falhar depois de o SSO já ter invalidado o token antigo, tenta
    uma vez mais antes de propagar: o token novo só existe na memória e o
    arquivo precisa recebê-lo para a cadeia (crons, outra máquina) não quebrar.
    """
    destino = Path(os.path.realpath(path))
    store = json.loads(destino.read_text(encoding="utf-8"))
    if store.get(char_id, {}).get("refresh_token") == novo:
        return
    store[char_id]["refresh_token"] = novo
    ultimo = None
    for _ in range(2):
        fd, tmp_nome = tempfile.mkstemp(dir=str(destino.parent), prefix=f".{destino.name}.",
                                        suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(store, fh, indent=2)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp_nome, 0o600)
            os.replace(tmp_nome, destino)
            return
        except OSError as exc:
            ultimo = exc
            try:
                os.unlink(tmp_nome)
            except OSError:
                pass
    raise ultimo


def access_token(char_id: str | int, tokens_path: Path | str = DEFAULT_TOKENS) -> str:
    """Access token de um personagem, com cache curto e rotação persistida."""
    chave = (str(char_id), str(Path(tokens_path).resolve()))
    agora = time.time()
    with _lock:
        item = _cache_tokens.get(chave)
    if item and item[1] > agora:
        return item[0]

    path = Path(tokens_path)
    store = json.loads(path.read_text(encoding="utf-8"))
    rec = store.get(str(char_id))
    if not rec:
        raise ValueError(f"personagem {char_id} sem token em {path}")
    body = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "refresh_token": rec["refresh_token"],
        "client_id": rec["client_id"],
    }).encode()
    req = urllib.request.Request(TOKEN_URL, data=body, headers={
        "Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as resp:
        tok = json.load(resp)
    novo = tok.get("refresh_token")
    if novo and novo != rec["refresh_token"]:
        _gravar_refresh(path, str(char_id), novo)
    expira_em = agora + float(tok.get("expires_in") or 1200) - 60
    with _lock:
        _cache_tokens[chave] = (tok["access_token"], expira_em)
    return tok["access_token"]


def fetch_assets(char_id: str | int, token: str, ttl: float = TTL_ASSETS) -> list[dict]:
    """Assets do personagem (paginado por X-Pages; a ESI devolve até 1000 por página)."""
    cid = int(char_id)
    agora = time.time()
    with _lock:
        item = _cache_assets.get(cid)
    if item and agora - item[0] < ttl:
        return item[1]
    dados: list[dict] = []
    pagina = 1
    paginas = 1
    while pagina <= paginas:
        lote, hdrs = _http_get_json(f"{ESI}/characters/{cid}/assets/?page={pagina}", token=token)
        if pagina == 1:
            paginas = max(1, int(hdrs.get("x-pages") or 1))
        dados.extend(lote)
        if not lote:
            break
        pagina += 1
    with _lock:
        _cache_assets[cid] = (time.time(), dados)
    return dados


def _is_estrutura(station_id: int) -> bool:
    """location_id ≥ 10^12 é citadel/estrutura; abaixo é estação NPC."""
    return int(station_id) >= 10 ** 12


def _estrutura_ordens(station_id: int, token: str | None,
                      ttl: float = TTL_PRECO) -> tuple[list | None, str]:
    """Livro inteiro de uma estrutura (cacheado). Devolve (ordens, erro).

    O endpoint ``/markets/structures/{id}/`` não aceita ``type_id``: baixar
    por tipo repetiria o livro inteiro N vezes. Página 1 sem acesso (401/403/
    404) vira erro descritivo; 401/403/404 nas páginas seguintes encerram a
    leitura com o que já veio.
    """
    if not token:
        return None, "estrutura exige token do personagem"
    agora = time.time()
    with _lock:
        item = _cache_estrutura.get(int(station_id))
    if item and agora - item[0] < ttl:
        return item[1], ""
    ordens: list[dict] = []
    pagina = 1
    paginas = 1
    while pagina <= paginas:
        url = f"{ESI}/markets/structures/{int(station_id)}/?page={pagina}"
        try:
            lote, hdrs = _http_get_json(url, token=token)
        except urllib.error.HTTPError as exc:
            if pagina == 1 and exc.code in (401, 403, 404):
                return None, f"sem acesso ao livro da estrutura (HTTP {exc.code})"
            if exc.code == 404:
                break
            return None, str(exc)
        if pagina == 1:
            paginas = max(1, int(hdrs.get("x-pages") or 1))
        if lote:
            ordens.extend(lote)
        if not lote:
            break
        pagina += 1
    with _lock:
        _cache_estrutura[int(station_id)] = (time.time(), ordens)
    return ordens, ""


def _min_sell_tipo(region_id: int, station_id: int, type_id: int,
                   token: str | None = None) -> float | None:
    """Menor preço de venda do tipo em estação NPC (None se não há ordem lá)."""
    orders: list[dict] = []
    pagina = 1
    paginas = 1
    while pagina <= paginas:
        url = (f"{ESI}/markets/{region_id}/orders/"
               f"?order_type=sell&type_id={type_id}&page={pagina}")
        try:
            lote, hdrs = _http_get_json(url)
        except urllib.error.HTTPError as exc:
            # A ESI responde 404 quando a página não tem ordens (não lista vazia):
            # na página 1 isso é "não há ordem"; nas seguintes, fim do livro.
            if exc.code == 404:
                break
            raise
        if pagina == 1:
            paginas = max(1, int(hdrs.get("x-pages") or 1))
        if lote:
            orders.extend(lote)
        if not lote:
            break
        pagina += 1
    return min_sell_at_station(orders, station_id).get(type_id)


def fetch_min_sell(region_id: int, station_id: int, type_ids, workers: int = 8,
                   ttl: float = TTL_PRECO, erros: dict | None = None,
                   token: str | None = None) -> dict[int, float]:
    """Menor sell por tipo, direto do livro da estação (com cache em memória).

    ``station_id`` pode ser estação NPC (livro público da região, consulta por
    tipo) ou estrutura (livro da estrutura baixado uma vez inteiro).
    """
    agora = time.time()
    alvo = [int(t) for t in type_ids]
    out: dict[int, float] = {}
    faltam = []
    for tid in alvo:
        with _lock:
            item = _cache_min_sell.get((int(region_id), int(station_id), tid))
        if item and agora - item[0] < ttl:
            if item[1] is not None:
                out[tid] = item[1]
        else:
            faltam.append(tid)

    if not faltam:
        return out

    if _is_estrutura(station_id):
        ordens, msg = _estrutura_ordens(station_id, token, ttl=ttl)
        if ordens is None:
            if erros is not None:
                erros["estrutura"] = msg
            return out
        mins = min_sell_at_station(ordens, station_id)
        for tid in faltam:
            with _lock:
                _cache_min_sell[(int(region_id), int(station_id), tid)] = (
                    time.time(), mins.get(tid))
            if tid in mins:
                out[tid] = mins[tid]
        return out

    def _tarefa(tid):
        return tid, _min_sell_tipo(region_id, station_id, tid, token)

    with ThreadPoolExecutor(max_workers=max(1, min(int(workers), len(faltam)))) as pool:
        futuros = {pool.submit(_tarefa, tid): tid for tid in faltam}
        for fut in as_completed(futuros):
            tid = futuros[fut]
            try:
                _, preco = fut.result()
            except Exception as exc:  # noqa: BLE001 — erro volta por tipo
                if erros is not None:
                    erros[tid] = str(exc)
                continue
            with _lock:
                _cache_min_sell[(int(region_id), int(station_id), tid)] = (
                    time.time(), preco)
            if preco is not None:
                out[tid] = preco
    return out


def limpar_cache() -> None:
    """Zera os caches de preço, assets e estrutura (testes e botão de recarregar)."""
    with _lock:
        _cache_min_sell.clear()
        _cache_estrutura.clear()
        _cache_assets.clear()
        _cache_tokens.clear()


def nomes_dos_tipos(type_ids=None, data_dir: Path | str | None = None) -> dict[int, str]:
    """Nomes dos tipos a partir do ``invTypes.csv`` do SDE (cache por diretório)."""
    if type_ids is not None and not type_ids:
        return {}
    base = Path(data_dir) if data_dir is not None else SDE_DIR
    chave = str(base.resolve())
    with _lock:
        nomes = _cache_nomes.get(chave)
    if nomes is None:
        paths = ensure_sde_files(base)
        nomes = {}
        with open(paths["invTypes.csv"], encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                try:
                    nome = row.get("typeName") or ""
                    tid = int(row["typeID"])
                except (TypeError, ValueError):
                    continue
                if nome:
                    nomes[tid] = nome
        with _lock:
            _cache_nomes[chave] = nomes
    if type_ids is None:
        return nomes
    return {int(t): nomes.get(int(t)) or str(int(t)) for t in type_ids}


def _nomes_esi(type_ids) -> dict[int, str]:
    """Completa nomes pela ESI (`POST /universe/names/`) — só inventory_type."""
    ids = sorted({int(t) for t in type_ids if int(t) > 0})
    out: dict[int, str] = {}
    for i in range(0, len(ids), 1000):
        lote = ids[i:i + 1000]
        req = urllib.request.Request(
            f"{ESI}/universe/names/", data=json.dumps(lote).encode(),
            headers={"Content-Type": "application/json", "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as resp:
            for item in json.load(resp):
                if item.get("category") == "inventory_type":
                    out[int(item["id"])] = item.get("name", "")
    return out


def ler_ordens_csv(path: Path | str) -> list[dict]:
    """Lê o CSV de ordens gravado por ``download_region_orders`` do app."""
    out = []
    with open(path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            try:
                out.append({
                    "type_id": int(row["type_id"]),
                    "location_id": int(float(row["location_id"])),
                    "price": float(row["price"]),
                    "is_buy_order": str(row.get("is_buy_order", "")).strip().lower() == "true",
                })
            except (KeyError, TypeError, ValueError):
                continue
    return out


def analyze(char_id: str | int, station_id: int, region_id: int, *,
            tokens_path: Path | str = DEFAULT_TOKENS, orders=None,
            ttl: float = TTL_PRECO, workers: int = 8, data_dir=None) -> dict:
    """Executa o 3.SELLING TOOL: saldo na estação → menor sell → preço proposto.

    ``orders`` permite passar um CSV já baixado (lista de dicts) em vez de
    consultar a ESI tipo a tipo — a comparação com o app/CSV fica offline.
    """
    token = access_token(char_id, tokens_path)
    assets = fetch_assets(char_id, token)
    quantities = assets_at_station(assets, station_id)

    erros: dict = {}
    if orders is not None:
        min_sell = min_sell_at_station(orders, station_id)
    else:
        min_sell = fetch_min_sell(region_id, station_id, quantities.keys(),
                                  workers=workers, ttl=ttl, erros=erros, token=token)

    nomes = nomes_dos_tipos(set(quantities) | set(min_sell), data_dir=data_dir)
    # SDE local pode ser mais velho que o item (tipo novo de evento/expansão):
    # só os ids sem nome no CSV caem na ESI.
    faltando = [tid for tid, nome in nomes.items() if nome == str(tid)]
    if faltando:
        try:
            nomes.update(_nomes_esi(faltando))
        except Exception as exc:  # noqa: BLE001 — nome faltando não derruba a lista
            erros["nomes"] = str(exc)
    plan = sell_plan(quantities, min_sell, nomes)
    # Erro de ESI num tipo não pode se disfarçar de "sem ordem de venda":
    # marca a linha e tira-a da contagem de «sem preço».
    for linha in plan["lines"]:
        linha["error"] = erros.get(linha["type_id"])
    com_erro = [linha for linha in plan["lines"] if linha.get("error") is not None]
    plan["totals"]["itens_com_erro"] = len(com_erro)
    plan["totals"]["itens_sem_preco"] = max(
        0, plan["totals"]["itens_sem_preco"] - len(com_erro))
    plan["totals"]["unidades_sem_preco"] = max(
        0, plan["totals"]["unidades_sem_preco"] - sum(int(linha["quantity"]) for linha in com_erro))
    return {
        "char_id": int(char_id),
        "station_id": int(station_id),
        "region_id": int(region_id),
        "lines": plan["lines"],
        "totals": plan["totals"],
        "errors": {str(k): v for k, v in erros.items()},
        "gerado": time.strftime("%d/%m/%Y %H:%M:%S"),
    }
