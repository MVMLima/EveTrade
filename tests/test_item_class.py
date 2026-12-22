"""Classificação revenda x estoque e o filtro por classe no relatório WAC."""
import pytest

from evetrade.core.item_class import (
    ESTOQUE,
    LABELS,
    REVENDA,
    ItemClassStore,
    summary,
)
from evetrade.core.wac import WacLedger


def tx(tid, type_id, qty, price):
    return {
        "transaction_id": tid,
        "type_id": type_id,
        "quantity": qty,
        "unit_price": price,
        "is_buy": True,
        "location_id": 60003760,
        "date": "2026-12-01T00:00:00Z",
    }


def test_store_define_e_remove_classe():
    st = ItemClassStore()
    st.set(34, REVENDA)
    assert st.of(34) == REVENDA
    assert st.classes() == {34: REVENDA}
    st.set(34, ESTOQUE)  # sobrescreve
    assert st.of(34) == ESTOQUE
    st.set(34, "")  # string vazia limpa
    assert st.of(34) == ""
    assert st.classes() == {}


def test_store_rejeita_classe_invalida_como_limpeza():
    st = ItemClassStore()
    st.set(34, REVENDA)
    st.set(34, "qualquer coisa")
    assert st.of(34) == ""


def test_store_set_many_e_counts():
    st = ItemClassStore()
    assert st.set_many([1, 2, 3], REVENDA) == 3
    st.set(4, ESTOQUE)
    c = st.counts()
    assert c[REVENDA] == 3
    assert c[ESTOQUE] == 1
    assert c[""] == 0


def test_summary_soma_capital_por_classe():
    rows = [
        {"type_id": 1, "classe": REVENDA, "total_cost": 1_000.0},
        {"type_id": 2, "classe": REVENDA, "total_cost": 500.0},
        {"type_id": 3, "classe": ESTOQUE, "total_cost": 250.0},
        {"type_id": 4, "classe": "", "total_cost": 100.0},
    ]
    s = summary(rows)
    assert s["por_classe"][REVENDA] == {"itens": 2, "capital": 1_500.0}
    assert s["por_classe"][ESTOQUE] == {"itens": 1, "capital": 250.0}
    assert s["sem_classe"] == {"itens": 1, "capital": 100.0}
    assert s["total"] == 4


def test_labels_cobrem_todas_as_classes():
    assert LABELS[REVENDA] == "Revenda"
    assert LABELS[ESTOQUE] == "Estoque/consumo"
    assert LABELS[""] == "Não classificado"


def test_report_filtra_por_classe():
    led = WacLedger()
    led.ingest([tx(1, 34, 10, 1_000.0), tx(2, 35, 5, 2_000.0)])
    classes = {34: REVENDA, 35: ESTOQUE}

    tudo = led.report(best_sell={34: 1_200.0}, classes=classes)
    assert {r["type_id"]: r["classe"] for r in tudo} == {34: REVENDA, 35: ESTOQUE}

    so_revenda = led.report(classes=classes, only_class=REVENDA)
    assert [r["type_id"] for r in so_revenda] == [34]

    sem_classe = led.report(classes={34: REVENDA}, only_class="")
    assert [r["type_id"] for r in sem_classe] == [35]


def test_report_sem_classes_mantem_comportamento_antigo():
    led = WacLedger()
    led.ingest([tx(1, 34, 10, 1_000.0)])
    linha = led.report()[0]
    assert "classe" not in linha  # classes=None não injeta a chave


def test_store_usavel_de_outra_thread():
    import threading

    st = ItemClassStore()
    led = WacLedger()
    st.set(34, REVENDA)
    led.ingest([tx(1, 34, 10, 1_000.0)])
    erros = []

    def _trabalho():
        try:
            assert st.classes() == {34: REVENDA}
            assert led.report(classes=st.classes())[0]["classe"] == REVENDA
        except Exception as exc:  # sqlite fora da thread original
            erros.append(exc)

    t = threading.Thread(target=_trabalho)
    t.start()
    t.join()
    assert not erros, erros


def test_report_ordena_por_capital_mesmo_filtrando():
    led = WacLedger()
    led.ingest([tx(1, 34, 100, 10.0), tx(2, 35, 1, 5_000.0)])
    classes = {34: REVENDA, 35: REVENDA}
    rows = led.report(classes=classes, only_class=REVENDA)
    assert [r["type_id"] for r in rows] == [35, 34]
    assert rows[0]["total_cost"] == pytest.approx(5_000.0)
