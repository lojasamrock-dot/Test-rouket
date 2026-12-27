"""Laboratorio de testes: registra cada palpite ANTES do resultado e compara com o acaso."""
import hashlib
import json
import sqlite3
import time
from contextlib import closing

import numpy as np

DB = "laboratorio.db"
VALIDADE_S = 180   # palpite automatico vence se a proxima rodada demorar mais que isso
AMOSTRA_MIN = 500


def _con():
    c = sqlite3.connect(DB, timeout=10)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS rodadas(id INTEGER PRIMARY KEY, roleta TEXT, mesa TEXT,
        id_externo TEXT, numero INTEGER, crupie TEXT, sentido TEXT, criado REAL,
        UNIQUE(roleta, mesa, id_externo));
    CREATE TABLE IF NOT EXISTS palpites(id INTEGER PRIMARY KEY, roleta TEXT, hipotese TEXT,
        versao TEXT, numeros TEXT, criado REAL, rodada_id INTEGER, acerto INTEGER);
    """)
    return c


def versao_regra(*arquivos):
    """Mudou o codigo, mudou a hipotese: resultados antigos nao se misturam."""
    h = hashlib.sha256()
    for a in arquivos:
        try:
            with open(a, "rb") as f:
                h.update(f.read())
        except OSError:
            pass
    return h.hexdigest()[:8]


def registrar_rodada(roleta, numero, mesa="manual", id_externo=None,
                     crupie="", sentido="Nao informado"):
    """Grava a rodada e liquida os palpites pendentes. Retorna False se duplicada."""
    agora = time.time()
    with closing(_con()) as c, c:
        cur = c.execute(
            "INSERT OR IGNORE INTO rodadas(roleta,mesa,id_externo,numero,crupie,sentido,criado) "
            "VALUES(?,?,?,?,?,?,?)",
            (roleta, mesa, id_externo, numero, crupie, sentido, agora))
        if cur.rowcount == 0:
            return False
        if id_externo is not None:
            c.execute("DELETE FROM palpites WHERE roleta=? AND rodada_id IS NULL AND criado<?",
                      (roleta, agora - VALIDADE_S))
        pend = c.execute("SELECT id,numeros FROM palpites WHERE roleta=? AND rodada_id IS NULL",
                         (roleta,)).fetchall()
        for pid, nums in pend:
            c.execute("UPDATE palpites SET rodada_id=?, acerto=? WHERE id=?",
                      (cur.lastrowid, int(numero in json.loads(nums)), pid))
    return True


def registrar_palpite(roleta, hipotese, numeros, versao):
    nums = sorted({int(n) for n in numeros if 0 <= int(n) <= 36})
    if not nums:
        return
    with closing(_con()) as c, c:
        c.execute("INSERT INTO palpites(roleta,hipotese,versao,numeros,criado) VALUES(?,?,?,?,?)",
                  (roleta, hipotese, versao, json.dumps(nums), time.time()))


def _p_valor(probs, acertos):
    """P(acertar >= observado por puro acaso), exata (binomial de Poisson)."""
    dist = np.zeros(len(probs) + 1)
    dist[0] = 1.0
    for i, p in enumerate(probs):
        dist[1:i + 2] = dist[1:i + 2] * (1 - p) + dist[:i + 1] * p
        dist[0] *= (1 - p)
    return float(min(1.0, dist[acertos:].sum()))


def relatorio(roleta):
    with closing(_con()) as c:
        linhas = c.execute(
            "SELECT hipotese,versao,numeros,acerto FROM palpites "
            "WHERE roleta=? AND rodada_id IS NOT NULL", (roleta,)).fetchall()
    grupos = {}
    for h, v, nums, a in linhas:
        grupos.setdefault((h, v), []).append((len(json.loads(nums)), a))
    res = []
    for (h, v), itens in grupos.items():
        n = len(itens)
        acertos = sum(a for _, a in itens)
        probs = [k / 37 for k, _ in itens]
        res.append({"Hipotese": h, "Versao": v, "Palpites": n, "Acertos": acertos,
                    "Taxa %": round(100 * acertos / n, 1),
                    "Acaso %": round(100 * sum(probs) / n, 1),
                    "Saldo (un)": sum(36 * a - k for k, a in itens),
                    "p": _p_valor(probs, acertos)})
    # Benjamini-Hochberg: corrige por testar muitas hipoteses ao mesmo tempo
    res.sort(key=lambda r: r["p"])
    menor = 1.0
    for i in range(len(res), 0, -1):
        r = res[i - 1]
        menor = min(menor, r["p"] * len(res) / i)
        r["q corrigido"] = round(menor, 4)
    for r in res:
        r["p"] = round(r["p"], 4)
        if r["Palpites"] < AMOSTRA_MIN:
            r["Veredito"] = "amostra pequena"
        elif r["q corrigido"] < 0.05 and r["Saldo (un)"] > 0:
            r["Veredito"] = "acima do acaso: confirmar com dados novos"
        else:
            r["Veredito"] = "compativel com o acaso"
    return res
