"""Testes do auto-update (evetrade/updater.py) contra repositórios git de verdade.

Nenhum teste toca a rede: o "GitHub" é um repositório bare em tmp_path, então o
`git fetch`/`git pull` é real e as decisões (ff-only, árvore suja, ahead/behind)
são exercitadas de fato, não em mock.
"""
import os
import subprocess

import pytest

from evetrade import updater

ENV_GIT = dict(
    os.environ,
    GIT_AUTHOR_NAME="teste", GIT_AUTHOR_EMAIL="teste@teste",
    GIT_COMMITTER_NAME="teste", GIT_COMMITTER_EMAIL="teste@teste",
    GIT_TERMINAL_PROMPT="0",
)


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True,
                          env=ENV_GIT, check=True).stdout.strip()


def commit(cwd, arquivo, texto, msg):
    (cwd / arquivo).write_text(texto)
    git(cwd, "add", "-A")
    git(cwd, "commit", "-m", msg)
    return git(cwd, "rev-parse", "--short", "HEAD")


@pytest.fixture
def par(tmp_path, monkeypatch):
    """(bare remoto, clone local) com um commit inicial já publicado."""
    monkeypatch.setattr(updater, "LOG", str(tmp_path / "update.log"))
    remoto = tmp_path / "remoto.git"
    git(tmp_path, "init", "--bare", "-b", "main", str(remoto))
    clone = tmp_path / "clone"
    git(tmp_path, "clone", str(remoto), str(clone))
    commit(clone, "a.txt", "1\n", "inicial")
    git(clone, "push", "-u", "origin", "main")
    return remoto, clone


def _outro_clone_publica(remoto, tmp_path, arquivo="b.txt"):
    """Um segundo clone faz commit e push — simula o push que vem do GitHub."""
    outro = tmp_path / "outro"
    if not outro.exists():
        git(tmp_path, "clone", str(remoto), str(outro))
    novo = commit(outro, arquivo, "2\n", "novo")
    git(outro, "push", "origin", "main")
    return novo


def test_diretorio_sem_git_nao_atualiza(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "LOG", str(tmp_path / "update.log"))
    solto = tmp_path / "solto"
    solto.mkdir()
    r = updater.checar_e_atualizar(str(solto))
    assert r["atualizado"] is False
    assert "clone git" in r["motivo"]


def test_repo_ancestral_nao_e_confundido_com_o_do_app(tmp_path, monkeypatch):
    """tmp_path está dentro do clone de ~/.hermes: o pai não pode ser adotado."""
    monkeypatch.setattr(updater, "LOG", str(tmp_path / "update.log"))
    raiz_pai = updater.raiz(str(tmp_path))
    if not raiz_pai:
        pytest.skip("tmp_path fora de qualquer repo git")
    filho = tmp_path / "app"
    filho.mkdir()
    r = updater.checar_e_atualizar(str(filho))
    assert r["atualizado"] is False
    assert "não é a raiz de um clone git" in r["motivo"]


def test_clone_em_dia_fica_em_silencio(par):
    _, clone = par
    st = updater.situacao(str(clone))
    assert st["ok"] is True and st["atras"] == 0 and st["frente"] == 0
    r = updater.checar_e_atualizar(str(clone))
    assert r["atualizado"] is False
    assert r["motivo"] == ""          # sem motivo = nada a reportar ao usuário


def test_commit_novo_no_remoto_e_instalado(par, tmp_path):
    remoto, clone = par
    antes = git(clone, "rev-parse", "--short", "HEAD")
    novo = _outro_clone_publica(remoto, tmp_path)
    r = updater.checar_e_atualizar(str(clone))
    assert r["atualizado"] is True
    assert r["commits"] == 1
    assert r["de"] == antes and r["para"] == novo
    assert (clone / "b.txt").read_text() == "2\n"
    assert "b.txt" in r["mudou"]
    assert r["precisa_pip"] is False


def test_pull_que_mexe_no_requirements_pede_pip(par, tmp_path):
    remoto, clone = par
    (clone / "requirements.txt").write_text("requests\n")
    git(clone, "add", "-A")
    git(clone, "commit", "-m", "base com requirements")
    git(clone, "push", "origin", "main")
    _outro_clone_publica(remoto, tmp_path, arquivo="requirements.txt")
    r = updater.checar_e_atualizar(str(clone))
    assert r["atualizado"] is True
    assert r["precisa_pip"] is True


def test_arvore_suja_nao_e_sobrescrita(par, tmp_path):
    remoto, clone = par
    _outro_clone_publica(remoto, tmp_path)
    (clone / "a.txt").write_text("mexido por ele\n")     # trabalho não commitado
    r = updater.checar_e_atualizar(str(clone))
    assert r["atualizado"] is False
    assert "alteração local" in r["motivo"]
    assert (clone / "a.txt").read_text() == "mexido por ele\n"
    assert not (clone / "b.txt").exists()


def test_commit_local_nao_enviado_bloqueia(par, tmp_path):
    remoto, clone = par
    commit(clone, "local.txt", "x\n", "commit só daqui")
    _outro_clone_publica(remoto, tmp_path)
    r = updater.checar_e_atualizar(str(clone))
    assert r["atualizado"] is False
    assert "não enviado" in r["motivo"]


def test_branch_sem_upstream_avisa(par):
    _, clone = par
    git(clone, "checkout", "-b", "sem-upstream")
    r = updater.checar_e_atualizar(str(clone))
    assert r["atualizado"] is False
    assert "sem upstream" in r["motivo"]


def test_remoto_inalcancavel_nao_levanta_excecao(par, tmp_path):
    remoto, clone = par
    condenado = str(remoto)
    git(clone, "remote", "set-url", "origin", condenado + "-nao-existe")
    r = updater.checar_e_atualizar(str(clone))
    assert r["atualizado"] is False
    assert "fetch falhou" in r["motivo"]
    assert (tmp_path / "update.log").read_text().count("fetch falhou") == 1


def test_registrar_nao_estoura_sem_permissao(tmp_path):
    updater.registrar("teste", str(tmp_path / "nao" / "existe" / "x.log"))
    assert (tmp_path / "nao" / "existe" / "x.log").exists()
