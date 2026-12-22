"""Sync de compras: persistência do refresh token rotacionado e isolamento por personagem.

O SSO pode devolver um ``refresh_token`` novo no /oauth/token. Se o sync não
gravar de volta, o token antigo é invalidado e a próxima execução falha — e no
caso deste app o mesmo arquivo alimenta os crons e a outra máquina.
"""
from __future__ import annotations

import json
import os
import stat

import pytest

from evetrade import wallet
from evetrade.core.wac import WacLedger


class _Resp:
    """Resposta mínima do urlopen usado por wallet.renovar."""

    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode()

    def read(self, *a):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _tokens(tmp_path, chars=("111",)):
    path = tmp_path / "eve_esi.json"
    path.write_text(json.dumps({
        cid: {"client_id": "abc", "nome": f"P{cid}",
              "refresh_token": "velho", "scopes": ["esi-wallet.read_character_wallet.v1"]}
        for cid in chars
    }))
    os.chmod(path, 0o600)
    return path


@pytest.fixture
def sso(monkeypatch):
    """Substitui o SSO e a carteira por respostas fixas; registra as chamadas."""
    chamadas = []

    def fake(payload):
        def urlopen(req, timeout=20):
            chamadas.append(req.data.decode())
            return _Resp(payload)
        monkeypatch.setattr(wallet.urllib.request, "urlopen", urlopen)
        monkeypatch.setattr(wallet, "fetch_transactions", lambda cid, tok: [_tx(1)])
        return chamadas
    return fake


def _tx(tid: int) -> dict:
    return {"transaction_id": tid, "type_id": 34, "quantity": 10, "unit_price": 5.0,
            "is_buy": True, "date": "2026-12-01T00:00:00Z"}


def test_persiste_refresh_token_rotacionado(tmp_path, sso):
    path = _tokens(tmp_path)
    sso({"access_token": "at", "refresh_token": "novo", "expires_in": 1200})
    ledger = WacLedger(str(tmp_path / "l.db"))

    linha = wallet.sync(ledger, path)[0]

    assert linha["erro"] == "", linha
    assert linha["novas"] == 1
    store = json.loads(path.read_text())
    assert store["111"]["refresh_token"] == "novo"
    assert store["111"]["client_id"] == "abc"          # resto do arquivo preservado
    assert store["111"]["scopes"], "scopes não podem ser perdidos"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not (tmp_path / "eve_esi.json.tmp").exists()


def test_sem_rotacao_nao_reescreve(tmp_path, sso):
    path = _tokens(tmp_path)
    antes = path.read_text()
    sso({"access_token": "at", "refresh_token": "velho", "expires_in": 1200})
    ledger = WacLedger(str(tmp_path / "l.db"))

    assert wallet.sync(ledger, path)[0]["erro"] == ""
    assert path.read_text() == antes


def test_grava_atraves_de_symlink(tmp_path, sso):
    """O caminho padrão vira symlink para a pasta sincronizada: gravar não pode
    substituir o link por um arquivo comum."""
    real = tmp_path / "sincronizada" / "eve_esi.json"
    real.parent.mkdir()
    _tokens(real.parent)
    (real.parent / "eve_esi.json").replace(real)
    link = tmp_path / "eve_esi.json"
    link.symlink_to(real)
    sso({"access_token": "at", "refresh_token": "novo", "expires_in": 1200})
    ledger = WacLedger(str(tmp_path / "l.db"))

    assert wallet.sync(ledger, link)[0]["erro"] == ""
    assert link.is_symlink(), "o symlink foi substituído por arquivo comum"
    assert json.loads(real.read_text())["111"]["refresh_token"] == "novo"


def test_personagem_com_erro_nao_interrompe_os_outros(tmp_path, sso, monkeypatch):
    path = _tokens(tmp_path, chars=("111", "222"))
    sso({"access_token": "at", "expires_in": 1200})

    def fetch(char_id, token):
        if char_id == "111":
            raise OSError("403 escopo ausente")
        return [_tx(7)]

    monkeypatch.setattr(wallet, "fetch_transactions", fetch)
    ledger = WacLedger(str(tmp_path / "l.db"))

    linhas = wallet.sync(ledger, path)
    por_id = {cid: ln for cid, ln in zip(["111", "222"], linhas, strict=True)}
    assert "403" in por_id["111"]["erro"]
    assert por_id["222"]["novas"] == 1
