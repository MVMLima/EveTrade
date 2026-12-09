"""Sincronização do histórico de compras do personagem com o ledger WAC.

Camada de I/O (rede + tokens), separada do core puro. Usada pela aba WAC da UI e
por tools/wac_report.py. Tokens: EVE_TOKENS ou ~/.hermes/.secrets/eve_esi.json.
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

from evetrade.core.wac import WacLedger

ESI = "https://esi.evetech.net"
DEFAULT_TOKENS = Path(os.environ.get("EVE_TOKENS", Path.home() / ".hermes/.secrets/eve_esi.json"))


def renovar(client_id: str, refresh_token: str) -> dict:
    """Renova o access token e devolve a resposta inteira do SSO.

    A resposta pode trazer um ``refresh_token`` novo. Quem chama tem de
    persistir: o token antigo deixa de valer e a cadeia quebra para os
    crons e para a outra máquina.
    """
    data = urllib.parse.urlencode(
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
        }
    ).encode()
    req = urllib.request.Request(
        "https://login.eveonline.com/v2/oauth/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def access_token(client_id: str, refresh_token: str) -> str:
    return renovar(client_id, refresh_token)["access_token"]


def _gravar_refresh(path: Path, char_id: str, novo: str) -> None:
    """Troca só o refresh_token do personagem, preservando o resto do arquivo.

    ``realpath`` importa: o caminho padrão pode ser um symlink para a pasta
    sincronizada entre as máquinas, e ``os.replace`` sobre o link o trocaria
    por um arquivo comum, matando a sincronização.
    """
    path = Path(os.path.realpath(path))
    store = json.loads(path.read_text(encoding="utf-8"))
    if store.get(char_id, {}).get("refresh_token") == novo:
        return
    store[char_id]["refresh_token"] = novo
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(store, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def fetch_transactions(char_id: str, token: str) -> list[dict]:
    req = urllib.request.Request(
        f"{ESI}/latest/characters/{char_id}/wallet/transactions/",
        headers={"Authorization": f"Bearer {token}", "User-Agent": "evetrade-wac"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def sync(ledger: WacLedger, tokens_path: Path | str = DEFAULT_TOKENS) -> list[dict]:
    """Sincroniza todos os personagens do arquivo de tokens.

    Retorna uma linha por personagem: nome, transações lidas, compras novas.
    Personagem que falhar entra com erro preenchido e não interrompe os outros.
    """
    path = Path(tokens_path)
    tokens = json.loads(path.read_text())
    out = []
    for char_id, info in tokens.items():
        linha = {
            "nome": info.get("nome", str(char_id)),
            "lidas": 0,
            "novas": 0,
            "erro": "",
        }
        try:
            tok = renovar(info["client_id"], info["refresh_token"])
            novo = tok.get("refresh_token")
            if novo and novo != info["refresh_token"]:
                try:
                    _gravar_refresh(path, str(char_id), novo)
                except OSError:
                    pass  # segue com o access token em mãos; o próximo sync acusa
                info["refresh_token"] = novo
            txs = fetch_transactions(char_id, tok["access_token"])
            linha["lidas"] = len(txs)
            linha["novas"] = ledger.ingest(txs)
        except Exception as exc:  # token expirado, rede, escopo
            linha["erro"] = str(exc)
        out.append(linha)
    return out
