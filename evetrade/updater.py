"""Auto-atualização do clone do EveTrade a partir do GitHub.

A abertura do app chama `checar_e_atualizar()`: faz `git fetch`, compara o HEAD
com o upstream da branch atual e, se houver commit novo, roda
`git pull --ff-only`. Nunca levanta exceção — sem rede, sem git, branch sem
upstream ou árvore suja devolvem `atualizado=False` com o motivo, e o app abre
normalmente.

Por que `--ff-only` e não `reset --hard`: o mesmo repositório é usado nas duas
máquinas e ele itera em branch de feature. `reset` transformaria trabalho não
commitado em perda silenciosa; com ff-only o pior caso é "não atualizei", que
aparece no motivo e no log.

O processo é reiniciado por quem chama (`os.execv`) porque os módulos já foram
importados: sem reexec, o `pull` só teria efeito na próxima abertura.
"""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(RAIZ, "eve_data", "update.log")
TIMEOUT_GIT = 20


def _git(caminho: str, *args: str, timeout: int = TIMEOUT_GIT) -> tuple[int, str, str]:
    """Roda git sem prompt interativo. Devolve (returncode, stdout, stderr)."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="true")
    try:
        p = subprocess.run(["git", *args], cwd=caminho, capture_output=True, text=True,
                           timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", f"{type(exc).__name__}: {exc}"
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def raiz(caminho: str | None = None) -> str | None:
    """Raiz do clone git que contém `caminho` (default: raiz deste pacote)."""
    rc, out, _ = _git(caminho or RAIZ, "rev-parse", "--show-toplevel")
    return out if rc == 0 and out else None


def situacao(caminho: str | None = None, fetch: bool = True) -> dict:
    """Estado do clone frente ao upstream. Nunca levanta exceção.

    Chaves: ok, motivo, raiz, branch, upstream, de (sha curto), atras (commits que
    faltam), frente (commits locais não enviados), sujo (lista de arquivos).
    `motivo` preenchido = não é possível atualizar com segurança.
    """
    base = caminho or RAIZ
    st = {"ok": False, "motivo": "", "raiz": base, "branch": "", "upstream": "",
          "de": "", "atras": 0, "frente": 0, "sujo": []}
    if not os.path.isdir(base):
        st["motivo"] = "diretório do app não existe"
        return st
    raiz_repo = raiz(base)
    if not raiz_repo:
        st["motivo"] = "não é um clone git (git indisponível ou sem .git)"
        return st
    # Repositório ancestral não serve: rodar dentro de outro clone (ex.: o backup
    # de ~/.hermes) faria o pull atualizar o repo errado, na branch errada.
    if os.path.realpath(raiz_repo) != os.path.realpath(base):
        st["motivo"] = f"não é a raiz de um clone git ({base} está dentro de {raiz_repo})"
        return st
    st["raiz"] = raiz_repo

    rc, branch, _ = _git(raiz_repo, "rev-parse", "--abbrev-ref", "HEAD")
    if rc != 0:
        st["motivo"] = "não foi possível ler a branch atual"
        return st
    if branch == "HEAD":
        st["motivo"] = "clone em detached HEAD (sem branch para acompanhar)"
        return st
    st["branch"] = branch

    rc, sha, _ = _git(raiz_repo, "rev-parse", "--short", "HEAD")
    st["de"] = sha if rc == 0 else ""

    rc, up, _ = _git(raiz_repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if rc != 0 or not up:
        st["motivo"] = f"branch {branch} sem upstream configurado"
        return st
    st["upstream"] = up

    rc, sujo, _ = _git(raiz_repo, "status", "--porcelain")
    st["sujo"] = [linha[3:] for linha in sujo.splitlines() if linha.strip()] if rc == 0 else []
    if st["sujo"]:
        st["motivo"] = f"{len(st['sujo'])} arquivo(s) com alteração local não commitada"
        return st

    if fetch:
        rc, _, err = _git(raiz_repo, "fetch", "--quiet", timeout=TIMEOUT_GIT * 2)
        if rc != 0:
            ultima = err.splitlines()[-1] if err else f"erro {rc}"
            st["motivo"] = f"git fetch falhou (sem rede?): {ultima}"
            return st

    rc, contagem, _ = _git(raiz_repo, "rev-list", "--left-right", "--count", "HEAD...@{u}")
    if rc != 0:
        st["motivo"] = f"não foi possível comparar com {up}"
        return st
    frente, atras = (int(x) for x in contagem.split())
    st.update(ok=True, frente=frente, atras=atras)
    if frente:
        st["motivo"] = f"{frente} commit(s) local(is) não enviado(s) — pull pode conflitar"
        st["ok"] = False
    return st


def atualizar(caminho: str | None = None) -> dict:
    """`git pull --ff-only` na branch atual. Devolve {atualizado, motivo}."""
    base = caminho or RAIZ
    rc, out, err = _git(base, "pull", "--ff-only", "--quiet", timeout=TIMEOUT_GIT * 3)
    if rc != 0:
        return {"atualizado": False, "motivo": f"git pull --ff-only falhou: {err or out}"}
    return {"atualizado": True, "motivo": ""}


def _mudou(raiz_repo: str, de: str, para: str) -> list[str]:
    if not de or not para:
        return []
    rc, out, _ = _git(raiz_repo, "diff", "--name-only", de, para)
    return out.splitlines() if rc == 0 else []


def instalar_requisitos(caminho: str | None = None, timeout: int = 240) -> dict:
    """`pip install -r requirements.txt` no próprio interpretador (o venv do app).

    Só é chamado quando o pull mexeu no requirements.txt: sem isso o app reinicia
    e morre no import de um pacote que ainda não existe nesta máquina.
    """
    base = caminho or RAIZ
    req = os.path.join(base, "requirements.txt")
    if not os.path.exists(req):
        return {"ok": True, "motivo": "sem requirements.txt"}
    try:
        p = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", req],
                           cwd=base, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "motivo": f"{type(exc).__name__}: {exc}"}
    if p.returncode != 0:
        linhas = (p.stderr or p.stdout).strip().splitlines()
        return {"ok": False, "motivo": linhas[-1] if linhas else "pip falhou"}
    return {"ok": True, "motivo": ""}


def registrar(linha: str, caminho_log: str | None = None) -> None:
    """Append no update.log. Falha de escrita não pode derrubar a abertura do app."""
    try:
        destino = caminho_log or LOG
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(destino, "a") as f:
            f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {linha}\n")
    except OSError:
        pass


def checar_e_atualizar(caminho: str | None = None, fetch: bool = True) -> dict:
    """Verifica e instala versão nova. Nunca levanta exceção.

    Devolve {atualizado, motivo, branch, de, para, commits, mudou, precisa_pip}.
    `atualizado=True` quer dizer que o clone mudou e o chamador deve reiniciar o
    processo para carregar o código novo.
    """
    try:
        st = situacao(caminho, fetch=fetch)
        resultado = {"atualizado": False, "motivo": st["motivo"], "branch": st["branch"],
                     "de": st["de"], "para": st["de"], "commits": 0, "mudou": [],
                     "precisa_pip": False}
        if not st["ok"]:
            if st["motivo"]:
                registrar(f"não atualizado — {st['motivo']}")
            return resultado
        if not st["atras"]:
            return resultado                      # já está na última versão: silêncio total
        r = atualizar(caminho)
        if not r["atualizado"]:
            resultado["motivo"] = r["motivo"]
            registrar(f"não atualizado — {r['motivo']}")
            return resultado
        _, novo, _ = _git(st["raiz"], "rev-parse", "--short", "HEAD")
        mudou = _mudou(st["raiz"], st["de"], novo)
        precisa_pip = any(m.endswith("requirements.txt") for m in mudou)
        resultado.update(atualizado=True, de=st["de"], para=novo, commits=st["atras"],
                         mudou=mudou, motivo="", precisa_pip=precisa_pip)
        aviso = (", requirements.txt mudou: rode pip install -r requirements.txt"
                 if precisa_pip else "")
        registrar(f"atualizado {st['de']} → {novo} em {st['branch']} "
                  f"({st['atras']} commit(s){aviso})")
        return resultado
    except Exception as exc:                      # noqa: BLE001 — abertura do app nunca cai aqui
        registrar(f"verificação falhou — {type(exc).__name__}: {exc}")
        return {"atualizado": False, "motivo": f"{type(exc).__name__}: {exc}",
                "branch": "", "de": "", "para": "", "commits": 0, "mudou": [],
                "precisa_pip": False}
