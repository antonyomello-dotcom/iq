"""
╔══════════════════════════════════════════════════════════════════════╗
║     CATALOGADOR QUADRANTE 5 VELAS — IQ OPTION — 7 DIAS             ║
║     Estratégia: 2 quadrantes Q1+Q2 → entrada minoria na 1ª vela Q3 ║
╚══════════════════════════════════════════════════════════════════════╝

LÓGICA:
  - Quadrante = 5 velas M1 começando em múltiplo de 5 (:00,:05,:10...)
  - Analisa Q1 + Q2 = 10 velas juntas
  - Conta verde vs vermelho nas 10 velas
  - Entrada: 1ª vela do Q3, direção = MINORIA das 10 velas
    (mais verde → entra PUT | mais vermelho → entra CALL)
  - Varre 7 dias de histórico e ranqueia os 6 melhores ativos/horários
"""

import time
import json
import os
import sys
from datetime import datetime, timedelta
from collections import defaultdict

# ─────────────────────────────────────────────
#  CONFIGURAÇÕES EDITÁVEIS
# ─────────────────────────────────────────────
CONFIG = {
    "email":    "antonyo.mello@gmail.com",      # sua conta IQ Option
    "senha":    "16253411Ac#",                # sua senha
    "dias":     10,                          # dias de histórico (editável)
    "top_ativos": 6,                        # quantas paridades no ranking
    "min_entradas": 5,                      # mínimo de sinais p/ ranquear
    "ativos": [                             # ativos para analisar (editável)
        "EURUSD-OTC", "EURGBP-OTC", "EURCHF-OTC",
        "GBPUSD-OTC", "GBPCHF-OTC", "AUDUSD-OTC",
        "EURUSD",     "GBPUSD",     "EURCHF",
        "NZDUSD-OTC", "USDGBP-OTC", "USDGBP-OTC",
    ],
}

# ─────────────────────────────────────────────
#  CORES DO TERMINAL
# ─────────────────────────────────────────────
class C:
    RESET  = "\033[0m"
    BOLD   = "\033[1m"
    GREEN  = "\033[92m"
    RED    = "\033[91m"
    YELLOW = "\033[93m"
    CYAN   = "\033[96m"
    WHITE  = "\033[97m"
    GRAY   = "\033[90m"
    BG_BLK = "\033[40m"

def banner():
    print(f"""
{C.CYAN}{C.BOLD}
╔══════════════════════════════════════════════════════════╗
║   QUADRANTE 5 VELAS — CATALOGADOR DE HISTÓRICO          ║
║   Analisa {CONFIG['dias']} dias | Top {CONFIG['top_ativos']} paridades | M1                   ║
╚══════════════════════════════════════════════════════════╝
{C.RESET}""")

# ─────────────────────────────────────────────
#  CONECTAR IQ OPTION
# ─────────────────────────────────────────────
def conectar():
    try:
        from iqoptionapi.stable_api import IQ_Option
    except ImportError:
        print(f"{C.RED}✗ iqoptionapi não instalada.{C.RESET}")
        print(f"{C.YELLOW}  Execute: pip install iqoptionapi{C.RESET}")
        sys.exit(1)

    print(f"{C.YELLOW}► Conectando à IQ Option...{C.RESET}")
    api = IQ_Option(CONFIG["email"], CONFIG["senha"])
    check, reason = api.connect()

    if not check:
        print(f"{C.RED}✗ Falha na conexão: {reason}{C.RESET}")
        sys.exit(1)

    api.change_balance("PRACTICE")
    print(f"{C.GREEN}✓ Conectado com sucesso!{C.RESET}\n")
    return api

# ─────────────────────────────────────────────
#  BUSCAR VELAS M1 DOS ÚLTIMOS N DIAS
# ─────────────────────────────────────────────
def buscar_velas(api, ativo, dias):
    """Busca velas M1 dos últimos N dias em blocos de 1000."""
    agora    = int(time.time())
    inicio   = agora - (dias * 86400)
    todas    = []
    t_atual  = agora

    while t_atual > inicio:
        try:
            velas = api.get_candles(ativo, 60, 1000, t_atual)
            if not velas:
                break
            velas_validas = [v for v in velas if v["from"] >= inicio]
            todas.extend(velas_validas)
            t_mais_antigo = min(v["from"] for v in velas)
            if t_mais_antigo <= inicio:
                break
            t_atual = t_mais_antigo - 1
            time.sleep(0.3)
        except Exception as e:
            print(f"  {C.GRAY}Erro ao buscar velas de {ativo}: {e}{C.RESET}")
            break

    # Ordenar por tempo e remover duplicatas
    todas = sorted({v["from"]: v for v in todas}.values(), key=lambda x: x["from"])
    return todas

# ─────────────────────────────────────────────
#  IDENTIFICAR COR DA VELA
# ─────────────────────────────────────────────
def cor_vela(vela):
    """Retorna 'verde' se fechou acima da abertura, 'vermelha' caso contrário."""
    return "verde" if vela["close"] >= vela["open"] else "vermelha"

# ─────────────────────────────────────────────
#  DETECTAR SINAIS DA ESTRATÉGIA
# ─────────────────────────────────────────────
def detectar_sinais(velas):
    """
    Varre as velas buscando padrões:
      Q1 = velas[i:i+5]   (minuto terminado em :00 ou :05)
      Q2 = velas[i+5:i+10]
      Entrada = velas[i+10] (1ª vela do Q3)
      Resultado = velas[i+11] (vela de entrada fechada)

    Retorna lista de sinais detectados.
    """
    sinais = []

    # Indexar velas por timestamp de abertura
    idx_por_ts = {v["from"]: v for v in velas}
    lista_ts   = sorted(idx_por_ts.keys())

    for ts in lista_ts:
        # Verifica se é início de quadrante (minuto terminado em :00 ou :05)
        dt = datetime.utcfromtimestamp(ts)
        if dt.minute % 5 != 0:
            continue

        # Montar Q1 (5 velas a partir de ts) e Q2 (5 velas seguintes)
        q1_velas = []
        q2_velas = []

        t = ts
        ok = True
        for _ in range(5):
            if t not in idx_por_ts:
                ok = False
                break
            q1_velas.append(idx_por_ts[t])
            t += 60
        if not ok:
            continue

        for _ in range(5):
            if t not in idx_por_ts:
                ok = False
                break
            q2_velas.append(idx_por_ts[t])
            t += 60
        if not ok:
            continue

        # Vela de entrada (1ª do Q3)
        ts_entrada = t
        if ts_entrada not in idx_por_ts:
            continue
        vela_entrada = idx_por_ts[ts_entrada]

        # Vela de resultado (2ª do Q3 — entrada M1 expira em 1min)
        ts_resultado = ts_entrada + 60
        if ts_resultado not in idx_por_ts:
            continue
        vela_resultado = idx_por_ts[ts_resultado]

        # ── Análise das 10 velas (Q1 + Q2) ──
        dez_velas = q1_velas + q2_velas
        qtd_verde   = sum(1 for v in dez_velas if cor_vela(v) == "verde")
        qtd_vermelha = 10 - qtd_verde

        # Sem sinal se empate
        if qtd_verde == qtd_vermelha:
            continue

        # Direção = MINORIA
        if qtd_verde > qtd_vermelha:
            direcao  = "PUT"    # maioria verde → entra na minoria vermelha
            maioria  = qtd_verde
            minoria  = qtd_vermelha
        else:
            direcao  = "CALL"   # maioria vermelha → entra na minoria verde
            maioria  = qtd_vermelha
            minoria  = qtd_verde

        # ── Resultado da entrada ──
        cor_ent = cor_vela(vela_entrada)
        if direcao == "CALL":
            win = cor_ent == "verde"
        else:
            win = cor_ent == "vermelha"

        dt_entrada = datetime.utcfromtimestamp(ts_entrada)

        sinais.append({
            "ts_q1_inicio":  ts,
            "ts_entrada":    ts_entrada,
            "dt_entrada":    dt_entrada,
            "hora":          dt_entrada.strftime("%H:%M"),
            "hora_h":        dt_entrada.hour,
            "direcao":       direcao,
            "maioria":       maioria,
            "minoria":       minoria,
            "win":           win,
            "q1_verde":      sum(1 for v in q1_velas if cor_vela(v) == "verde"),
            "q2_verde":      sum(1 for v in q2_velas if cor_vela(v) == "verde"),
        })

    return sinais

# ─────────────────────────────────────────────
#  ANALISAR ATIVO E CALCULAR ESTATÍSTICAS
# ─────────────────────────────────────────────
def analisar_ativo(api, ativo, dias):
    print(f"  {C.GRAY}Buscando velas: {ativo}...{C.RESET}", end="", flush=True)
    velas = buscar_velas(api, ativo, dias)

    if len(velas) < 20:
        print(f" {C.RED}sem dados suficientes{C.RESET}")
        return None

    sinais = detectar_sinais(velas)
    print(f" {C.GREEN}{len(velas)} velas | {len(sinais)} sinais{C.RESET}")

    if not sinais:
        return None

    # ── Estatísticas por horário ──
    por_hora = defaultdict(lambda: {"wins": 0, "total": 0, "calls": 0, "puts": 0})
    for s in sinais:
        h = s["hora"]
        por_hora[h]["total"] += 1
        por_hora[h]["wins"]  += 1 if s["win"] else 0
        por_hora[h]["calls"] += 1 if s["direcao"] == "CALL" else 0
        por_hora[h]["puts"]  += 1 if s["direcao"] == "PUT" else 0

    # ── Estatísticas globais ──
    total = len(sinais)
    wins  = sum(1 for s in sinais if s["win"])
    wr    = round(wins / total * 100, 1) if total else 0

    # ── Melhores horários (mín. CONFIG['min_entradas'] sinais) ──
    melhores = []
    for hora, st in sorted(por_hora.items()):
        if st["total"] < CONFIG["min_entradas"]:
            continue
        wr_h = round(st["wins"] / st["total"] * 100, 1)
        melhores.append({
            "hora":  hora,
            "total": st["total"],
            "wins":  st["wins"],
            "wr":    wr_h,
            "calls": st["calls"],
            "puts":  st["puts"],
        })
    melhores.sort(key=lambda x: (-x["wr"], -x["total"]))

    return {
        "ativo":    ativo,
        "total":    total,
        "wins":     wins,
        "wr":       wr,
        "por_hora": dict(por_hora),
        "melhores": melhores,
        "sinais":   sinais,
    }

# ─────────────────────────────────────────────
#  EXIBIR RANKING FINAL
# ─────────────────────────────────────────────
def exibir_ranking(resultados, dias):
    print(f"\n{C.CYAN}{C.BOLD}{'═'*62}")
    print(f"  RANKING — TOP {CONFIG['top_ativos']} PARIDADES | ÚLTIMOS {dias} DIAS")
    print(f"{'═'*62}{C.RESET}\n")

    # Ordenar por win rate geral (mínimo 5 sinais)
    validos = [r for r in resultados if r and r["total"] >= CONFIG["min_entradas"]]
    validos.sort(key=lambda x: (-x["wr"], -x["total"]))
    top = validos[:CONFIG["top_ativos"]]

    if not top:
        print(f"{C.RED}Nenhum ativo com sinais suficientes.{C.RESET}")
        return

    for i, r in enumerate(top, 1):
        cor = C.GREEN if r["wr"] >= 60 else C.YELLOW if r["wr"] >= 50 else C.RED
        print(f"{C.BOLD}#{i} {r['ativo']}{C.RESET}")
        print(f"    Win rate geral: {cor}{C.BOLD}{r['wr']}%{C.RESET}  "
              f"({r['wins']}/{r['total']} sinais)")

        # Top 3 melhores horários desse ativo
        top3 = r["melhores"][:3]
        if top3:
            print(f"    {C.CYAN}Melhores horários:{C.RESET}")
            for h in top3:
                cor_h = C.GREEN if h["wr"] >= 65 else C.YELLOW if h["wr"] >= 50 else C.RED
                dir_txt = ""
                if h["calls"] > h["puts"]:
                    dir_txt = f"  → CALL ({h['calls']}x)"
                elif h["puts"] > h["calls"]:
                    dir_txt = f"  → PUT  ({h['puts']}x)"
                print(f"      {C.WHITE}{h['hora']}{C.RESET}  "
                      f"{cor_h}{h['wr']}%{C.RESET}  "
                      f"({h['wins']}/{h['total']}){dir_txt}")
        print()

    # ── Tabela consolidada de melhores horários (todos ativos top) ──
    print(f"{C.CYAN}{C.BOLD}{'─'*62}")
    print(f"  MELHORES HORÁRIOS CONSOLIDADOS (top {CONFIG['top_ativos']} ativos)")
    print(f"{'─'*62}{C.RESET}")
    print(f"  {'Horário':<8} {'Ativo':<16} {'WR%':>6} {'Sinais':>8} {'Direção':>8}")
    print(f"  {'─'*7} {'─'*15} {'─'*6} {'─'*8} {'─'*8}")

    consolidado = []
    for r in top:
        for h in r["melhores"][:5]:
            consolidado.append({
                "hora":  h["hora"],
                "ativo": r["ativo"],
                "wr":    h["wr"],
                "total": h["total"],
                "dir":   "CALL" if h["calls"] >= h["puts"] else "PUT",
            })
    consolidado.sort(key=lambda x: (-x["wr"], x["hora"]))

    for c in consolidado[:20]:
        cor = C.GREEN if c["wr"] >= 65 else C.YELLOW if c["wr"] >= 50 else C.RED
        print(f"  {c['hora']:<8} {c['ativo']:<16} "
              f"{cor}{c['wr']:>5.1f}%{C.RESET} {c['total']:>8}   {c['dir']:>8}")

# ─────────────────────────────────────────────
#  SALVAR RELATÓRIO JSON
# ─────────────────────────────────────────────
def salvar_relatorio(resultados, dias):
    ts  = datetime.now().strftime("%Y%m%d_%H%M%S")
    nome = f"relatorio_quadrante_{ts}.json"

    dados = {
        "gerado_em": datetime.now().isoformat(),
        "dias_analisados": dias,
        "estrategia": "Quadrante 5 Velas — minoria Q1+Q2 → entrada 1ª vela Q3",
        "ativos": []
    }

    validos = [r for r in resultados if r and r["total"] >= CONFIG["min_entradas"]]
    validos.sort(key=lambda x: (-x["wr"], -x["total"]))

    for r in validos[:CONFIG["top_ativos"]]:
        dados["ativos"].append({
            "ativo":          r["ativo"],
            "win_rate_geral": r["wr"],
            "total_sinais":   r["total"],
            "wins":           r["wins"],
            "melhores_horarios": r["melhores"][:10],
        })

    with open(nome, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)

    print(f"\n{C.GREEN}✓ Relatório salvo: {nome}{C.RESET}")
    return nome

# ─────────────────────────────────────────────
#  MENU INTERATIVO
# ─────────────────────────────────────────────
def menu_config():
    print(f"{C.YELLOW}╔══ CONFIGURAÇÃO ══════════════════════════════════╗{C.RESET}")
    print(f"{C.YELLOW}║{C.RESET}  Dias a analisar  : {C.WHITE}{CONFIG['dias']}{C.RESET}")
    print(f"{C.YELLOW}║{C.RESET}  Top paridades    : {C.WHITE}{CONFIG['top_ativos']}{C.RESET}")
    print(f"{C.YELLOW}║{C.RESET}  Mín. sinais      : {C.WHITE}{CONFIG['min_entradas']}{C.RESET}")
    print(f"{C.YELLOW}║{C.RESET}  Ativos           : {C.WHITE}{len(CONFIG['ativos'])} configurados{C.RESET}")
    print(f"{C.YELLOW}╚══════════════════════════════════════════════════╝{C.RESET}\n")

    resp = input(f"  Alterar dias de análise? [{CONFIG['dias']}] (Enter para manter): ").strip()
    if resp.isdigit():
        CONFIG["dias"] = int(resp)

    resp = input(f"  Top paridades? [{CONFIG['top_ativos']}] (Enter para manter): ").strip()
    if resp.isdigit():
        CONFIG["top_ativos"] = int(resp)

    print()

# ─────────────────────────────────────────────
#  MAIN
# ─────────────────────────────────────────────
def main():
    banner()
    menu_config()

    api = conectar()

    print(f"{C.CYAN}► Analisando {len(CONFIG['ativos'])} ativos nos últimos {CONFIG['dias']} dias...{C.RESET}\n")

    resultados = []
    for ativo in CONFIG["ativos"]:
        try:
            r = analisar_ativo(api, ativo, CONFIG["dias"])
            resultados.append(r)
        except Exception as e:
            print(f"  {C.RED}Erro em {ativo}: {e}{C.RESET}")
        time.sleep(0.5)

    exibir_ranking(resultados, CONFIG["dias"])
    salvar_relatorio(resultados, CONFIG["dias"])

    print(f"\n{C.CYAN}► Análise concluída!{C.RESET}")
    input(f"\n{C.GRAY}Pressione Enter para sair...{C.RESET}")

if __name__ == "__main__":
    main()