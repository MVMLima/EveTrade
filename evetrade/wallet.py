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


def access_token(client_id: str, refresh_token: str) -> str:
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
        return json.load(resp)["access_token"]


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
            tok = access_token(info["client_id"], info["refresh_token"])
            txs = fetch_transactions(char_id, tok)
            linha["lidas"] = len(txs)
            linha["novas"] = ledger.ingest(txs)
        except Exception as exc:  # token expirado, rede, escopo
            linha["erro"] = str(exc)
        out.append(linha)
    return out
