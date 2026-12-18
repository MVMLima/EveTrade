"""Motor puro de valoração de cinturão de asteroide (Survey Scanner).

O Survey Scanner devolve só nome de minério e quantidade; a decisão de quem
minera é outra: quanto o cinturão vale em ISK e em que ordem minerar. Cada
minério tem duas saídas em Jita 4-4 — refinar e vender os minerais, ou
comprimir e vender os comprimidos — e a melhor depende do rendimento de
refino (por lote de ``portion_size``), da profundidade dos livros de compra
e das taxas de venda.

Este módulo é puro por construção: não acessa rede, Tkinter nem estado
global. Quem chama entrega o texto do scanner, o catálogo vindo do SDE e os
livros de ordem já coletados; assim o cálculo pode ser conferido à mão em
teste e reaproveitado pela UI e por scripts de linha de comando.
"""

import math
import re
import unicodedata

BASE_YIELDS = {
    "npc": 0.50,
    "athanor": 0.51,
    "athanor_rig": 0.55,   # Athanor + rig T2 de highsec (base 55%)
    "tatara": 0.52,
    "tatara_rig": 0.56,
}

_DEFAULT_PARAMS = {
    "base_yield": 0.50,
    "reprocessing": 0,
    "efficiency": 0,
    "ore_skill": 0,
    "implant": 0.0,
    "refine_tax": 0.0,
    "sales_tax": 0.0,
}

# Unidades que o scanner/colagem podem colar junto do número. A ordem importa:
# prefixos mais longos primeiro ("unidades" antes de "un") para que o casamento
# não pare no meio da palavra. O NFKC transforma "m³" em "m3", mas mantemos
# as duas formas e também a variante cirílica que aparece em clientes russos.
_UNIT_PATTERN = r"unidades|units|un|km|m3|m³|м3|м³|m|м|u"

# Número com separador de milhar (ponto, vírgula ou espaço) ou decimal simples.
# O lookbehind evita começar no meio de outro número e também impede que o "3"
# de "m3" (volume normalizado pelo NFKC) vire quantidade.
_NUMBER_RE = re.compile(
    r"(?<![\w.,])(\d{1,3}(?:[ .,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
)

_SUFFIX_RE = re.compile(
    r"\s*(" + _UNIT_PATTERN + r")(?![a-zа-я²³0-9])",
    re.IGNORECASE,
)


def reprocess_yield(base, reprocessing=0, efficiency=0, ore_skill=0,
                    implant=0.0, tax=0.0):
    """Rendimento fracionário de refino para a base e os skills informados.

    A fórmula do EVE é multiplicativa: skills somam pontos percentuais sobre
    a base e a taxa de refino desconta do resultado final. Devolvo o float
    sem arredondar porque arredondar aqui acumularia erro na quantidade de
    minerais (que é piso de um produto por lote); a exibição é que arredonda.

    Skills fora de 0–5 não são clampados de propósito: a validação é de quem
    chama, e esconder um valor inválido atrás de um clamp mascararia erro de
    entrada.
    """
    return (
        base
        * (1 + 0.03 * reprocessing)
        * (1 + 0.02 * efficiency)
        * (1 + 0.02 * ore_skill)
        * (1 + implant)
        * (1 - tax)
    )


def _build_ore_pattern(catalog):
    """Compila o regex de nomes de minério, do mais longo para o mais curto.

    Ordenar por tamanho evita que "Veldspar" case antes de "Veldspar II-Grade"
    na mesma posição; a fronteira de letra/dígito impede casar "Veldspar" no
    meio de outra palavra.
    """
    name_to_tid = catalog.get("name_to_tid") or {}
    if not name_to_tid:
        return None, {}
    lookup = {name.lower(): tid for name, tid in name_to_tid.items()}
    names = sorted(lookup, key=len, reverse=True)
    alternatives = "|".join(re.escape(name) for name in names)
    pattern = re.compile(
        rf"(?<![a-z0-9])({alternatives})(?![a-z0-9])",
        re.IGNORECASE,
    )
    return pattern, lookup


def _parse_number(token):
    """Converte um token numérico já validado para inteiro.

    "12.345" e "12,345" são milhares quando o padrão tem grupos de três
    dígitos; "1.5" e "1,5" são decimais e viram int(float(...)) porque
    quantidade de minério é contagem inteira.
    """
    cleaned = token.replace(" ", "")
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", cleaned):
        return int(re.sub(r"[.,]", "", cleaned))
    if re.fullmatch(r"\d+[.,]\d+", cleaned):
        return int(float(cleaned.replace(",", ".")))
    return int(cleaned)


def _extract_quantity(segment):
    """Extrai a quantidade de um trecho de texto, ignorando distância/volume.

    Distância (km/m) e volume (m³) também são números na linha, mas não são
    minério. Quantidade rotulada ("un") vence número solto; entre candidatos
    soltos fica o maior, porque a coluna de quantidade costuma ser a maior
    das que sobram quando a distância vem sem unidade.
    """
    labelled = []
    candidates = []
    for match in _NUMBER_RE.finditer(segment):
        value = _parse_number(match.group(1))
        suffix = _SUFFIX_RE.match(segment[match.end():])
        if suffix is None:
            candidates.append(value)
            continue
        unit = suffix.group(1).lower()
        if unit in {"m3", "m³", "м3", "м³", "km", "m", "м"}:
            continue
        labelled.append(value)
    if labelled:
        return max(labelled)
    if candidates:
        return max(candidates)
    return None


def parse_survey(text, catalog):
    """Lê o texto do Survey Scanner (ou lista "Minério quantidade").

    Devolve ``{"lines": [...], "ignored": [...]}`` com as linhas agregadas por
    ``type_id`` na ordem de primeira aparição. Linhas vazias somem em silêncio
    (fim de colagem); linhas sem minério conhecido (cabeçalhos) e linhas de
    minério sem quantidade > 0 vão para ``ignored`` com o motivo, para a UI
    mostrar o que foi descartado em vez de perder dado sem avisar.
    """
    pattern, lookup = _build_ore_pattern(catalog)
    ores = catalog.get("ores") or {}
    names = catalog.get("names") or {}
    ignored = []
    order = []
    accumulated = {}

    for raw_line in (text or "").splitlines():
        line = unicodedata.normalize("NFKC", raw_line).replace("\xa0", " ").strip()
        if not line:
            continue
        match = pattern.search(line) if pattern else None
        if match is None:
            ignored.append({"text": raw_line, "reason": "sem_minerio"})
            continue
        # "Compressed Veldspar 100" contém o nome do minério cru: se aceitasse,
        # a contagem de unidades comprimidas entraria como se fosse minério cru.
        if line[:match.start()].rstrip().lower().endswith("compressed"):
            ignored.append({"text": raw_line, "reason": "sem_minerio"})
            continue
        tid = lookup[match.group(1).lower()]
        # O nome pode conter dígito ("Veldspar 0-Grade"): só procurar número
        # no trecho antes/depois do nome, nunca dentro dele.
        quantity = _extract_quantity(line[match.end():])
        if quantity is None:
            quantity = _extract_quantity(line[:match.start()])
        if quantity is None or quantity <= 0:
            ignored.append({"text": raw_line, "reason": "sem_quantidade"})
            continue
        if tid not in accumulated:
            accumulated[tid] = 0
            order.append(tid)
        accumulated[tid] += quantity

    lines = []
    for tid in order:
        name = ores.get(tid, {}).get("name") or names.get(tid, str(tid))
        lines.append({"type_id": tid, "name": name, "quantity": accumulated[tid]})
    return {"lines": lines, "ignored": ignored}


def walk_buy_book(levels, qty):
    """Consome ``qty`` unidades na escada de ordens de compra do hub.

    Ordens de compra são executadas do maior preço para o menor; o que passa
    do volume total disponível vira ``shortfall`` em vez de ser vendido a um
    preço inventado. O livro pode chegar em qualquer ordem, então ordeno aqui
    e descarto níveis sem preço ou volume positivo.
    """
    remaining = int(qty)
    if remaining <= 0:
        return {"proceeds": 0.0, "filled": 0, "avg_price": 0.0, "shortfall": 0}
    valid = sorted(
        (
            (float(price), int(volume))
            for price, volume in (levels or [])
            if float(price) > 0 and int(volume) > 0
        ),
        key=lambda level: level[0],
        reverse=True,
    )
    proceeds = 0.0
    filled = 0
    for price, volume in valid:
        take = min(remaining, volume)
        proceeds += take * price
        filled += take
        remaining -= take
        if remaining == 0:
            break
    avg_price = proceeds / filled if filled else 0.0
    return {
        "proceeds": proceeds,
        "filled": filled,
        "avg_price": avg_price,
        "shortfall": max(0, int(qty) - filled),
    }


def compute_belt(lines, catalog, books, params=None):
    """Valora um cinturão: rota por minério, totais, ranking e minerais.

    ``lines`` pode vir direto de ``parse_survey`` ou de outra fonte; re-agrego
    por ``type_id`` por segurança, já que duas linhas do mesmo minério teriam
    de ser somadas antes de qualquer piso de refino. ``books`` são as ordens
    de compra de Jita 4-4 por ``type_id`` (minerais e comprimidos).

    Para cada minério comparo a rota de refino (rendimento × receita de cada
    mineral no livro, líquida de sales tax) com a de vender comprimido
    (contagem de unidades preservada, volume reduzido). O valor do minério é
    o da rota escolhida; rota sem receita realizável (todos os livros vazios)
    fica ``"none"`` e entra em ``missing_price``.
    """
    effective = dict(_DEFAULT_PARAMS)
    if params:
        effective.update(params)
    yield_frac = reprocess_yield(
        effective["base_yield"],
        effective["reprocessing"],
        effective["efficiency"],
        effective["ore_skill"],
        effective["implant"],
        effective["refine_tax"],
    )
    sales_tax = effective["sales_tax"]
    ores = catalog.get("ores") or {}
    names = catalog.get("names") or {}
    books = books or {}

    aggregated = {}
    order = []
    for line in lines or []:
        tid = int(line["type_id"])
        qty = int(line.get("quantity", 0))
        if tid not in aggregated:
            aggregated[tid] = 0
            order.append(tid)
        aggregated[tid] += qty

    result_lines = []
    total_units = 0
    total_raw_m3 = 0.0
    total_compressed_m3 = 0.0
    total_value = 0.0
    total_refine = 0.0
    total_compress = 0.0
    total_minerals = {}

    for tid in order:
        if tid not in ores:
            raise ValueError(f"Minério {tid} ausente do catálogo")
        ore = ores[tid]
        units = aggregated[tid]
        name = ore.get("name") or names.get(tid, str(tid))
        volume = float(ore.get("volume") or 0.0)
        raw_m3 = units * volume
        compressed_volume = ore.get("compressed_volume")
        if compressed_volume is not None:
            compressed_m3 = units * float(compressed_volume)
        else:
            compressed_m3 = raw_m3 / 100.0

        # Rota refino: a receita de cada mineral é por lote de portion_size,
        # então o piso é calculado sobre units × qty_por_portion × rendimento
        # dividido pelo tamanho do lote (100 para minério cru).
        portion_size = int(ore.get("portion_size") or 0)
        mineral_lines = []
        for mineral_tid, qty_per_portion in (ore.get("materials") or {}).items():
            if portion_size > 0:
                out_qty = math.floor(
                    units * int(qty_per_portion) * yield_frac / portion_size
                )
            else:
                out_qty = 0
            out_qty = max(0, int(out_qty))
            walk = walk_buy_book(books.get(mineral_tid, []), out_qty)
            gross = walk["proceeds"]
            net = gross * (1 - sales_tax)
            mineral_lines.append({
                "type_id": mineral_tid,
                "name": names.get(mineral_tid, str(mineral_tid)),
                "units": out_qty,
                "sold": walk["filled"],
                "avg_price": walk["avg_price"],
                "gross": gross,
                "net": net,
                "shortfall": walk["shortfall"],
            })
            if out_qty > 0:
                total_minerals[mineral_tid] = (
                    total_minerals.get(mineral_tid, 0) + out_qty
                )
        refine_isk = sum(mineral["net"] for mineral in mineral_lines)
        refine_complete = all(mineral["shortfall"] == 0 for mineral in mineral_lines)
        refine = {
            "isk": refine_isk,
            "isk_per_m3": refine_isk / raw_m3 if raw_m3 > 0 else 0.0,
            "complete": refine_complete,
            "minerals": mineral_lines,
        }

        # Rota comprimido: comprimir preserva a contagem de unidades (100 raws
        # viram 100 comprimidas); o que muda é o volume e o livro consultado.
        compressed_tid = ore.get("compressed_tid")
        compressed = {
            "available": False,
            "reason": None,
            "type_id": compressed_tid,
            "isk": None,
            "isk_per_m3": None,
            "complete": False,
            "sold": 0,
            "shortfall": units,
            "avg_price": 0.0,
        }
        compressed_book = books.get(compressed_tid, []) if compressed_tid is not None else []
        if compressed_tid is None:
            compressed["reason"] = "sem versão comprimida"
        elif not compressed_book:
            compressed["reason"] = "sem livro de compra"
        else:
            walk = walk_buy_book(compressed_book, units)
            compressed_isk = walk["proceeds"] * (1 - sales_tax)
            compressed.update({
                "available": True,
                "isk": compressed_isk,
                "isk_per_m3": compressed_isk / raw_m3 if raw_m3 > 0 else 0.0,
                "complete": walk["shortfall"] == 0,
                "sold": walk["filled"],
                "shortfall": walk["shortfall"],
                "avg_price": walk["avg_price"],
            })

        # Decisão: maior ISK realizado entre as rotas que produzem receita;
        # empate prefere a rota completa e, persistindo, "refine".
        options = []
        if refine_isk > 0:
            options.append(("refine", refine_isk, refine_complete))
        compressed_isk_value = compressed["isk"] or 0.0
        if compressed["available"] and compressed_isk_value > 0:
            options.append(("compress", compressed_isk_value, compressed["complete"]))
        if options:
            route, value, _ = max(
                options,
                key=lambda option: (
                    option[1],
                    option[2],
                    1 if option[0] == "refine" else 0,
                ),
            )
        else:
            route = "none"
            value = 0.0
        isk_per_m3 = value / raw_m3 if raw_m3 > 0 else 0.0

        line = {
            "type_id": tid,
            "name": name,
            "units": units,
            "raw_m3": raw_m3,
            "compressed_m3": compressed_m3,
            "yield_frac": yield_frac,
            "refine": refine,
            "compressed": compressed,
            "route": route,
            "value": value,
            "isk_per_m3": isk_per_m3,
            "rank": 0,
            "value_share": 0.0,
        }
        result_lines.append(line)
        total_units += units
        total_raw_m3 += raw_m3
        total_compressed_m3 += compressed_m3
        total_value += value
        total_refine += refine_isk
        total_compress += compressed_isk_value

    result_lines.sort(key=lambda line: (-line["isk_per_m3"], -line["value"], line["name"]))
    incomplete = []
    missing_price = []
    for rank, line in enumerate(result_lines, start=1):
        line["rank"] = rank
        line["value_share"] = line["value"] / total_value if total_value > 0 else 0.0
        if line["route"] == "none":
            missing_price.append(line["type_id"])
        elif line["route"] == "refine":
            if not line["refine"]["complete"]:
                incomplete.append(line["type_id"])
        elif not line["compressed"]["complete"]:
            incomplete.append(line["type_id"])

    totals = {
        "units": total_units,
        "raw_m3": total_raw_m3,
        "compressed_m3": total_compressed_m3,
        "value": total_value,
        "value_refine": total_refine,
        "value_compress": total_compress,
        "minerals": total_minerals,
        "best_ore": result_lines[0]["type_id"] if result_lines else None,
        "missing_price": missing_price,
        "incomplete": incomplete,
    }
    return {
        "lines": result_lines,
        "totals": totals,
        "params": {**effective, "yield_frac": yield_frac},
    }
