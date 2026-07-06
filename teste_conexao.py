import webview
import threading
import time
from iqoptionapi.stable_api import IQ_Option


# ==============================================================================
# UTILITÁRIOS
# ==============================================================================

def cor_vela(v: dict) -> str:
    return "verde" if float(v["close"]) > float(v["open"]) else "vermelha"


def calcular_bollinger(closes: list, periodo: int = 20, desvio: float = 2.0):
    """
    Calcula as Bandas de Bollinger (SMA + desvio padrão) sobre os últimos
    `periodo` fechamentos. Retorna (banda_superior, media, banda_inferior).
    Retorna (None, None, None) se não houver dados suficientes.
    """
    if len(closes) < periodo:
        return None, None, None

    janela = closes[-periodo:]
    media  = sum(janela) / periodo
    variancia = sum((c - media) ** 2 for c in janela) / periodo
    dp = variancia ** 0.5

    banda_superior = media + desvio * dp
    banda_inferior = media - desvio * dp
    return banda_superior, media, banda_inferior


def calcular_ma(closes: list, periodo: int):
    """Calcula a Média Móvel Simples (SMA) com base no período escolhido."""
    if len(closes) < periodo:
        return None
    return sum(closes[-periodo:]) / periodo


def detectar_engolfo(v_ant: dict, v_atu: dict) -> str | None:
    """
    Detecta padrão de engolfo entre duas velas.
    """
    o_ant = float(v_ant["open"])
    c_ant = float(v_ant["close"])
    o_atu = float(v_atu["open"])
    c_atu = float(v_atu["close"])

    corpo_ant_max = max(o_ant, c_ant)
    corpo_ant_min = min(o_ant, c_ant)

    if (c_ant < o_ant and
        c_atu > o_atu and
        c_atu > corpo_ant_max and
        o_atu < corpo_ant_min):
        return "alta"

    if (c_ant > o_ant and
        c_atu < o_atu and
        c_atu < corpo_ant_min and
        o_atu > corpo_ant_max):
        return "baixa"

    return None


# ==============================================================================
# BRIDGE PYTHON ↔ WEBVIEW
# ==============================================================================

class API_Bridge:
    def __init__(self):
        self.Iq               = None
        self.conectado        = False
        self.robo_rodando     = False

        # Sessão
        self.saldo_inicial    = 0.0
        self.lucro_sessao     = 0.0
        self.melhor_lucro     = 0.0
        self.stop_loss_atual  = 0.0
        self.stop_movel_ativo = False
        self.trades           = 0
        self.wins             = 0
        self.losses           = 0

    def realizar_login(self, email: str, senha: str, conta: str) -> dict:
        try:
            print(f"[*] Conectando: {email} [{conta}]")
            self.Iq = IQ_Option(email, senha)
            ok, erro = self.Iq.connect()
            if ok:
                self.Iq.change_balance(conta)
                saldo          = self.Iq.get_balance()
                self.conectado = True
                print(f"[*] Conectado! Saldo: ${saldo:.2f}")
                return {"status": "sucesso", "saldo": saldo}
            return {"status": "erro", "mensagem": str(erro)}
        except Exception as e:
            return {"status": "erro", "mensagem": str(e)}

    def alternar_robo(self, estado: bool, ativo: str, valor: float,
                      expiracao: int, stop_win: float, stop_loss: float,
                      gales: int, multiplicador: float,
                      stop_movel_gatilho: float,
                      bb_periodo: int, bb_desvio: float, bb_tolerancia: float,
                      ma_periodo: int) -> dict:
        if not self.conectado:
            return {"status": "erro", "mensagem": "API desconectada!"}

        self.robo_rodando = estado

        if self.robo_rodando:
            try:
                self.saldo_inicial    = self.Iq.get_balance()
                self.lucro_sessao     = 0.0
                self.melhor_lucro     = 0.0
                self.stop_loss_atual  = float(stop_loss)
                self.stop_movel_ativo = False
                self.trades           = 0
                self.wins             = 0
                self.losses           = 0
            except:
                pass

            cfg = {
                "ativo":              ativo.upper(),
                "valor":              float(valor),
                "expiracao":          int(expiracao),
                "stop_win":           float(stop_win),
                "stop_loss":          float(stop_loss),
                "max_gales":          int(gales),
                "multiplicador":      float(multiplicador),
                "stop_movel_gatilho": float(stop_movel_gatilho),
                "bb_periodo":         int(bb_periodo),
                "bb_desvio":          float(bb_desvio),
                "bb_tolerancia":      float(bb_tolerancia),
                "ma_periodo":         int(ma_periodo),
            }
            threading.Thread(
                target=self._loop_robo, args=(cfg,), daemon=True
            ).start()
            return {"status": "sucesso", "mensagem": "Robô iniciado com filtro MA!"}

        return {"status": "alerta", "mensagem": "Robô parado."}

    def _js(self, codigo: str) -> None:
        try:
            webview.windows[0].evaluate_js(codigo)
        except:
            pass

    def _atualizar_saldos(self) -> None:
        try:
            saldo_atual       = self.Iq.get_balance()
            self.lucro_sessao = saldo_atual - self.saldo_inicial
            sinal = "+" if self.lucro_sessao >= 0 else ""
            cor   = "positivo" if self.lucro_sessao >= 0 else "negativo"
            wr    = (self.wins / self.trades * 100) if self.trades > 0 else 0
            self._js(
                f"atualizarSaldos({self.lucro_sessao:.2f},'{sinal}','{cor}',"
                f"{self.trades},{self.wins},{self.losses},{wr:.1f})"
            )
        except:
            pass

    def _checar_stop_movel(self, cfg: dict) -> None:
        gatilho = cfg["stop_movel_gatilho"]
        if gatilho <= 0:
            return
        if self.lucro_sessao >= gatilho:
            if self.lucro_sessao > self.melhor_lucro:
                self.melhor_lucro = self.lucro_sessao
            novo = round(self.melhor_lucro - (gatilho * 0.5), 2)
            if novo > self.stop_loss_atual:
                self.stop_loss_atual  = novo
                self.stop_movel_ativo = True
                print(f"[*] STOP MÓVEL → SL: ${self.stop_loss_atual:.2f}")
                self._js(f"atualizarStopMovel({self.stop_loss_atual:.2f})")

    def _loop_robo(self, cfg: dict) -> None:
        ativo_raw = cfg["ativo"]
        ativo     = ativo_raw if ativo_raw.endswith("-OTC") else f"{ativo_raw}-OTC"
        tf        = 60   # M1
        periodo_bb = cfg["bb_periodo"]
        periodo_ma = cfg["ma_periodo"]
        ultima_vela_processada = None

        print(f"[*] Robô iniciado | {ativo} | Bollinger({periodo_bb}) | Filtro MA({periodo_ma})")
        self._js("atualizarStatus('🔍 Monitorando tendências e toques nas bandas...', 'alerta')")

        while self.robo_rodando:
            try:
                if cfg["stop_win"] > 0 and self.lucro_sessao >= cfg["stop_win"]:
                    self._js(f"encerrarPorStop('🏆 STOP WIN! +${self.lucro_sessao:.2f}')")
                    self.robo_rodando = False
                    break

                if cfg["stop_loss"] < 0 and self.lucro_sessao <= self.stop_loss_atual:
                    tipo = "MÓVEL" if self.stop_movel_ativo else "FIXO"
                    self._js(f"encerrarPorStop('🛑 STOP LOSS {tipo}! ${self.lucro_sessao:.2f}')")
                    self.robo_rodando = False
                    break

                max_periodo = max(periodo_bb, periodo_ma)
                qtd_velas = max(max_periodo + 10, 40)
                velas = self.Iq.get_candles(ativo, tf, qtd_velas, time.time())
                if not velas or len(velas) < max_periodo + 2:
                    time.sleep(1)
                    continue

                preco_atual = float(velas[-1]["close"])
                self._js(f"atualizarPreco('{ativo}', {preco_atual:.5f})")

                v_fechadas = velas[:-1]
                ts_ultima  = v_fechadas[-1].get("from", 0)

                closes = [float(v["close"]) for v in v_fechadas]
                banda_sup, banda_media, banda_inf = calcular_bollinger(closes, periodo_bb, cfg["bb_desvio"])
                valor_ma = calcular_ma(closes, periodo_ma)

                if banda_sup is not None:
                    self._js(f"atualizarBollinger({banda_sup:.5f}, {banda_media:.5f}, {banda_inf:.5f})")
                
                if valor_ma is not None:
                    self._js(f"atualizarMediaMovel({valor_ma:.5f})")

                if ts_ultima == ultima_vela_processada:
                    time.sleep(0.5)
                    continue

                ultima_vela_processada = ts_ultima

                if len(v_fechadas) < 2 or banda_sup is None or valor_ma is None:
                    time.sleep(0.5)
                    continue

                v_ant = v_fechadas[-2]
                v_atu = v_fechadas[-1]

                engolfo = detectar_engolfo(v_ant, v_atu)

                largura_sup = banda_sup - banda_media
                largura_inf = banda_media - banda_inf
                tol = cfg["bb_tolerancia"] / 100.0

                limite_sup = banda_sup - (largura_sup * tol)
                limite_inf = banda_inf + (largura_inf * tol)

                maior_maxima = max(float(v_ant["max"]), float(v_atu["max"]))
                menor_minima = min(float(v_ant["min"]), float(v_atu["min"]))

                dist_sup_pips = banda_sup - maior_maxima
                dist_inf_pips = menor_minima - banda_inf
                self._js(f"atualizarDiagnostico('{engolfo or 'nenhum'}', {dist_sup_pips:.5f}, {dist_inf_pips:.5f})")

                # --- Lógica de filtragem por Média Móvel ---
                if engolfo == "baixa":
                    tocou_banda = maior_maxima >= limite_sup
                    if tocou_banda:
                        # Só entra em PUT se o preço estiver ABAIXO da média móvel
                        if preco_atual < valor_ma:
                            print(f"[*] ✅ PUT Confirmado: Preço ({preco_atual:.5f}) abaixo da MA ({valor_ma:.5f})")
                            self._js("atualizarSinal('baixa', 'confirmado')")
                            threading.Thread(target=self._executar_com_gale, args=(cfg, ativo, "put", cfg["valor"], 0), daemon=True).start()
                        else:
                            print(f"[*] ⛔ PUT Bloqueado: Preço ({preco_atual:.5f}) acima da MA ({valor_ma:.5f})")
                            self._js("atualizarStatus('⚠️ Engolfo de baixa contra a tendência (Preço > Média) — ignorado', 'alerta')")
                            self._js("atualizarSinal('baixa', 'bloqueado_tendencia')")
                    else:
                        self._js("atualizarStatus('⚠️ Engolfo de baixa sem tocar a banda superior, ignorado', 'alerta')")
                        self._js("atualizarSinal('baixa', 'bloqueado')")

                elif engolfo == "alta":
                    tocou_banda = menor_minima <= limite_inf
                    if tocou_banda:
                        # Só entra em CALL se o preço estiver ACIMA da média móvel
                        if preco_atual > valor_ma:
                            print(f"[*] ✅ CALL Confirmado: Preço ({preco_atual:.5f}) acima da MA ({valor_ma:.5f})")
                            self._js("atualizarSinal('alta', 'confirmado')")
                            threading.Thread(target=self._executar_com_gale, args=(cfg, ativo, "call", cfg["valor"], 0), daemon=True).start()
                        else:
                            print(f"[*] ⛔ CALL Bloqueado: Preço ({preco_atual:.5f}) abaixo da MA ({valor_ma:.5f})")
                            self._js("atualizarStatus('⚠️ Engolfo de alta contra a tendência (Preço < Média) — ignorado', 'alerta')")
                            self._js("atualizarSinal('alta', 'bloqueado_tendencia')")
                    else:
                        self._js("atualizarStatus('⚠️ Engolfo de alta sem tocar a banda inferior, ignorado', 'alerta')")
                        self._js("atualizarSinal('alta', 'bloqueado')")
                else:
                    self._js("atualizarStatus('🔍 Monitorando tendências e toques nas bandas...', 'alerta')")
                    self._js("atualizarSinal('none', 'aguardando')")

                time.sleep(0.5)
            except Exception as e:
                print(f"[-] Erro loop: {e}")
                time.sleep(2)

    def _executar_com_gale(self, cfg: dict, ativo: str, direcao: str, valor: float, gale_num: int) -> None:
        try:
            saldo_antes = self.Iq.get_balance()
        except:
            self._js("atualizarStatus('❌ Erro ao ler saldo', 'erro')")
            return

        try:
            print(f"[*] buy() {direcao.upper()} ${valor:.2f} gale={gale_num}")
            ok, id_ordem = self.Iq.buy(valor, ativo, direcao, cfg["expiracao"])
        except Exception as e:
            print(f"[-] Erro buy: {e}")
            self._js("atualizarStatus('❌ Falha ao enviar ordem', 'erro')")
            return

        if not ok or id_ordem is None:
            self._js("atualizarStatus('❌ Ordem rejeitada pela corretora', 'erro')")
            return

        if gale_num == 0:
            self.trades += 1

        label = f"Gale {gale_num}" if gale_num > 0 else "Entrada"
        self._js(f"atualizarStatus('⚡ {label} {direcao.upper()} ${valor:.2f} — aguardando resultado...', 'sucesso')")

        time.sleep(cfg["expiracao"] * 60 + 3)

        try:
            saldo_depois = self.Iq.get_balance()
            diff         = round(saldo_depois - saldo_antes, 2)
            win          = diff > 0
        except:
            diff, win = round(-valor, 2), False

        self.lucro_sessao = round(self.lucro_sessao + diff, 2)

        if win:
            self.wins += 1
            print(f"[*] WIN +${diff:.2f} | Sessão: ${self.lucro_sessao:.2f}")
            self._js(f"atualizarStatus('✅ WIN +${diff:.2f}', 'sucesso')")
        else:
            self.losses += 1
            print(f"[*] LOSS ${diff:.2f} | Sessão: ${self.lucro_sessao:.2f}")

            prox = gale_num + 1
            if prox <= cfg["max_gales"] and self.robo_rodando:
                novo_valor     = round(valor * cfg["multiplicador"], 2)
                lucro_pos_gale = round(self.lucro_sessao - novo_valor, 2)

                if cfg["stop_loss"] < 0 and lucro_pos_gale <= self.stop_loss_atual:
                    print(f"[*] Gale cancelado — violaria Stop Loss")
                    self._js("atualizarStatus('⛔ Gale cancelado — protegendo SL', 'alerta')")
                else:
                    print(f"[*] GALE {prox}/{cfg['max_gales']} → ${novo_valor:.2f}")
                    self._js(f"atualizarStatus('🔄 GALE {prox}/{cfg['max_gales']} ${novo_valor:.2f}...', 'alerta')")
                    self._executar_com_gale(cfg, ativo, direcao, novo_valor, prox)
                    return
            else:
                self._js(f"atualizarStatus('❌ LOSS ${diff:.2f}', 'erro')")

        self._atualizar_saldos()
        self._checar_stop_movel(cfg)
        self._js("atualizarStatus('🔍 Monitorando tendências e toques nas bandas...', 'alerta')")
        self._js("atualizarSinal('none', 'aguardando')")


# ==============================================================================
# INTERFACE HTML
# ==============================================================================
HTML_INTERFACE = """
<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>VSR Bollinger Engolfo — IQ Option</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:Arial,sans-serif;background:#131722;color:#fff;
  padding:10px;font-size:13px}
.box{background:#1c2030;padding:12px;border-radius:7px;margin-bottom:8px}
h2{text-align:center;color:#00e676;margin-bottom:10px;font-size:14px;letter-spacing:1px}
label{display:block;margin:7px 0 2px;color:#b2b5be;font-size:10px;text-transform:uppercase}
input,select{width:100%;padding:6px 8px;border:1px solid #3f4257;border-radius:4px;
  background:#2a2e43;color:#fff;font-size:12px}
.r2{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.btn{width:100%;padding:10px;border:none;border-radius:5px;font-weight:bold;
  cursor:pointer;margin-top:8px;font-size:13px}
.btn-blue{background:#2196f3;color:#fff}
.btn-green{background:#00e676;color:#131722}
.btn-red{background:#ff1744!important;color:#fff!important}
.oculto{display:none}

.sess-box{border-radius:6px;overflow:hidden;margin-bottom:8px}
.sess-row{display:flex;justify-content:space-between;align-items:center;
  padding:7px 11px;font-size:12px}
.sess-top{background:rgba(0,230,118,.1);border:1px solid #00e676;
  border-radius:6px 6px 0 0}
.sess-top.neg{background:rgba(255,23,68,.1);border-color:#ff1744}
.sess-bot{background:rgba(33,150,243,.08);border:1px solid #2196f322;
  border-radius:0 0 6px 6px;border-top:none}
.sv-big{font-weight:bold;font-size:16px;color:#00e676}
.sv-big.neg{color:#ff1744}
.sv-sm{font-size:11px;color:#2196f3;font-weight:bold}

.mkt-box{background:#1c2030;border-radius:7px;padding:10px;margin-bottom:8px}
.mkt-row{display:flex;justify-content:space-between;align-items:center;
  padding:5px 0;border-bottom:1px solid #1c203066;font-size:11px}
.mkt-row:last-child{border-bottom:none}
.mkt-lbl{color:#b2b5be}
.mkt-val{font-weight:bold}
.mkt-val.sup{color:#ff1744}
.mkt-val.inf{color:#00e676}
.mkt-val.ma{color:#2196f3}

.sig-box{border-radius:6px;padding:10px;text-align:center;margin-bottom:8px;
  font-size:12px;font-weight:bold;transition:all .3s;
  background:#2a2e43;border:1px solid #3f4257;color:#b2b5be}
.sig-box.alta{background:rgba(0,230,118,.12);border-color:#00e676;color:#00e676}
.sig-box.baixa{background:rgba(255,23,68,.12);border-color:#ff1744;color:#ff1744}
.sig-box.bloq{background:rgba(255,152,0,.12);border-color:#ff9800;color:#ff9800}
.sig-box.conf{background:rgba(33,150,243,.12);border-color:#2196f3;color:#2196f3}

#resultado{padding:8px;border-radius:4px;text-align:center;font-size:11px;
  font-weight:bold;display:none;margin-top:6px}
.sucesso{background:rgba(0,230,118,.2);color:#00e676;border:1px solid #00e676}
.erro{background:rgba(255,23,68,.2);color:#ff1744;border:1px solid #ff1744}
.alerta{background:rgba(255,152,0,.2);color:#ff9800;border:1px solid #ff9800}

#badgeMovel{display:none;background:rgba(33,150,243,.15);border:1px solid #2196f3;
  color:#2196f3;border-radius:4px;padding:5px 8px;font-size:10px;
  text-align:center;margin-top:5px}
</style>
</head>
<body>

<div id="painelSessao" class="oculto">
  <div class="sess-box">
    <div class="sess-row sess-top" id="linhaTop">
      <span style="color:#b2b5be">📈 Sessão</span>
      <span class="sv-big" id="vSessao">+$0.00</span>
    </div>
    <div class="sess-row sess-bot">
      <span style="color:#b2b5be">Trades <b id="vTrades">0</b></span>
      <span style="color:#00e676">W <b id="vWins">0</b></span>
      <span style="color:#ff1744">L <b id="vLosses">0</b></span>
      <span class="sv-sm" id="vWR">0%</span>
    </div>
  </div>

  <div class="mkt-box">
    <div class="mkt-row">
      <span class="mkt-lbl">Ativo</span>
      <span class="mkt-val" id="mAtivo">—</span>
    </div>
    <div class="mkt-row">
      <span class="mkt-lbl">Preço</span>
      <span class="mkt-val" id="mPreco">—</span>
    </div>
    <div class="mkt-row">
      <span class="mkt-lbl">Banda Superior</span>
      <span class="mkt-val sup" id="mBandaSup">—</span>
    </div>
    <div class="mkt-row">
      <span class="mkt-lbl">Média Bollinger</span>
      <span class="mkt-val" id="mBandaMedia">—</span>
    </div>
    <div class="mkt-row">
      <span class="mkt-lbl">Banda Inferior</span>
      <span class="mkt-val inf" id="mBandaInf">—</span>
    </div>
    <div class="mkt-row">
      <span class="mkt-lbl">Média Móvel (SMA)</span>
      <span class="mkt-val ma" id="mMediaMovel">—</span>
    </div>
  </div>

  <div class="mkt-box">
    <div class="mkt-row">
      <span class="mkt-lbl">Último engolfo</span>
      <span class="mkt-val" id="dEngolfo">—</span>
    </div>
    <div class="mkt-row">
      <span class="mkt-lbl">Falta p/ tocar Superior</span>
      <span class="mkt-val" id="dDistSup">—</span>
    </div>
    <div class="mkt-row">
      <span class="mkt-lbl">Falta p/ tocar Inferior</span>
      <span class="mkt-val" id="dDistInf">—</span>
    </div>
  </div>

  <div class="sig-box" id="sigBox">
    🔍 Monitorando tendências e toques nas bandas...
  </div>
</div>

<div class="box" id="secaoLogin">
  <h2>VSR Bollinger Engolfo — IQ Option</h2>
  <label>E-mail</label>
  <input type="email" id="email" placeholder="seu@email.com" value="antonyo.mello@gmail.com">
  <label>Senha</label>
  <input type="password" id="senha" placeholder="••••••••" value="16253411Ac#">
  <label>Conta</label>
  <select id="conta">
    <option value="PRACTICE">PRACTICE — Demo</option>
    <option value="REAL">REAL ⚠</option>
  </select>
  <button class="btn btn-blue" onclick="conectar()">🔌 CONECTAR</button>
  <div id="resultado"></div>
</div>

<div class="box oculto" id="secaoOp">
  <h2>Configurações</h2>

  <label>Paridade</label>
  <select id="ativo">
    <option value="EURUSD-OTC">EURUSD-OTC</option>
    <option value="EURGBP-OTC">EURGBP-OTC</option>
    <option value="GBPUSD-OTC">GBPUSD-OTC</option>
    <option value="USDJPY-OTC">USDJPY-OTC</option>
    <option value="AUDUSD-OTC">AUDUSD-OTC</option>
    <option value="USDCAD-OTC">USDCAD-OTC</option>
    <option value="EURUSD">EURUSD</option>
    <option value="EURGBP">EURGBP</option>
    <option value="GBPUSD">GBPUSD</option>
    <option value="USDJPY">USDJPY</option>
  </select>

  <div class="r2">
    <div>
      <label>Período Bollinger</label>
      <input type="number" id="bbPeriodo" value="20" min="5" max="100">
    </div>
    <div>
      <label>Desvio Padrão</label>
      <input type="number" id="bbDesvio" value="2" min="0.5" max="4" step="0.1">
    </div>
  </div>

  <div class="r2">
    <div>
      <label>Tolerância de Toque (%)</label>
      <input type="number" id="bbTolerancia" value="0" min="0" max="50" step="1">
    </div>
    <div>
      <label>Período Média Móvel</label>
      <input type="number" id="maPeriodo" value="21" min="2" max="500">
    </div>
  </div>

  <div class="r2">
    <div>
      <label>Entrada ($)</label>
      <input type="number" id="valor" value="2" min="1" step="0.5">
    </div>
    <div>
      <label>Expiração (min)</label>
      <input type="number" id="expiracao" value="1" min="1" max="5">
    </div>
  </div>

  <div class="r2">
    <div>
      <label>Stop Win ($)</label>
      <input type="number" id="stopWin" value="50" min="1">
    </div>
    <div>
      <label>Stop Loss ($)</label>
      <input type="number" id="stopLoss" value="-30" max="0">
    </div>
  </div>

  <div class="r2">
    <div>
      <label>Gales</label>
      <select id="gales">
        <option value="0">Sem Gale</option>
        <option value="1">1 Gale</option>
        <option value="2" selected>2 Gales</option>
        <option value="3">3 Gales</option>
      </select>
    </div>
    <div>
      <label>Multiplicador</label>
      <input type="number" id="mult" value="2.2" step="0.1" min="1.5">
    </div>
  </div>

  <label>Stop Móvel — gatilho ($)
    <small style="color:#555">(0 = desativado)</small>
  </label>
  <input type="number" id="stopMovel" value="20" min="0">
  <div id="badgeMovel">
    🟦 STOP MÓVEL ATIVO — SL protegido: +$<span id="slVal">0.00</span>
  </div>

  <button id="btnPlay" class="btn btn-green" onclick="alternar()">
    ▶ INICIAR ROBÔ
  </button>
  <div id="resultado"></div>
</div>

<script>
let ligado = false;

async function conectar(){
  mostrar('Conectando...','alerta');
  const r = await window.pywebview.api.realizar_login(
    document.getElementById('email').value,
    document.getElementById('senha').value,
    document.getElementById('conta').value
  );
  if(r.status==='sucesso'){
    document.getElementById('secaoLogin').classList.add('oculto');
    document.getElementById('secaoOp').classList.remove('oculto');
    document.getElementById('painelSessao').classList.remove('oculto');
    document.getElementById('resultado').style.display='none';
  } else {
    mostrar(r.mensagem || 'Erro ao conectar','erro');
  }
}

async function alternar(){
  ligado = !ligado;
  const btn = document.getElementById('btnPlay');
  if(ligado){
    btn.textContent='■ PARAR ROBÔ';
    btn.classList.add('btn-red');
  } else {
    btn.textContent='▶ INICIAR ROBÔ';
    btn.classList.remove('btn-red');
    document.getElementById('badgeMovel').style.display='none';
    resetarSessao();
    setSinal('none','aguardando');
  }
  const r = await window.pywebview.api.alternar_robo(
    ligado,
    document.getElementById('ativo').value,
    document.getElementById('valor').value,
    document.getElementById('expiracao').value,
    document.getElementById('stopWin').value,
    document.getElementById('stopLoss').value,
    document.getElementById('gales').value,
    document.getElementById('mult').value,
    document.getElementById('stopMovel').value,
    document.getElementById('bbPeriodo').value,
    document.getElementById('bbDesvio').value,
    document.getElementById('bbTolerancia').value,
    document.getElementById('maPeriodo').value
  );
  mostrar(r.mensagem, r.status==='sucesso'?'sucesso':r.status==='alerta'?'alerta':'erro');
}

function atualizarSaldos(sessao, sinal, cor, trades, wins, losses, wr){
  const top = document.getElementById('linhaTop');
  const sv  = document.getElementById('vSessao');
  top.className = 'sess-row sess-top' + (cor==='negativo'?' neg':'');
  sv.className  = 'sv-big' + (cor==='negativo'?' neg':'');
  sv.textContent = sinal+'$'+Math.abs(parseFloat(sessao)).toFixed(2);
  document.getElementById('vTrades').textContent = trades;
  document.getElementById('vWins').textContent   = wins;
  document.getElementById('vLosses').textContent = losses;
  document.getElementById('vWR').textContent     = wr+'%';
}

function atualizarPreco(a, p){
  document.getElementById('mAtivo').textContent = a;
  document.getElementById('mPreco').textContent = parseFloat(p).toFixed(5);
}

function atualizarBollinger(sup, media, inf){
  document.getElementById('mBandaSup').textContent   = parseFloat(sup).toFixed(5);
  document.getElementById('mBandaMedia').textContent = parseFloat(media).toFixed(5);
  document.getElementById('mBandaInf').textContent   = parseFloat(inf).toFixed(5);
}

function atualizarMediaMovel(valor){
  document.getElementById('mMediaMovel').textContent = parseFloat(valor).toFixed(5);
}

function atualizarDiagnostico(engolfo, distSup, distInf){
  document.getElementById('dEngolfo').textContent =
    engolfo === 'nenhum' ? '— nenhum —' : engolfo.toUpperCase();

  const dSup = document.getElementById('dDistSup');
  const dInf = document.getElementById('dDistInf');

  dSup.textContent = distSup <= 0 ? '✅ tocou/ultrapassou' : distSup.toFixed(5);
  dSup.style.color = distSup <= 0 ? '#00e676' : '#b2b5be';

  dInf.textContent = distInf <= 0 ? '✅ tocou/ultrapassou' : distInf.toFixed(5);
  dInf.style.color = distInf <= 0 ? '#00e676' : '#b2b5be';
}

function atualizarSinal(tipo, estado){
  setSinal(tipo, estado);
}

function setSinal(tipo, estado){
  const box = document.getElementById('sigBox');
  box.className = 'sig-box';
  if(estado==='confirmado'){
    box.className += tipo==='alta' ? ' alta' : ' baixa';
    const dir = tipo==='alta' ? 'CALL (banda inferior)' : 'PUT (banda superior)';
    box.textContent = '✅ Engolfo de reversão confirmado! Entrando '+dir+'...';
  } else if(estado==='bloqueado'){
    box.className += ' bloq';
    const banda = tipo==='alta' ? 'inferior' : 'superior';
    box.textContent = '⚠️ Engolfo sem tocar a banda '+banda+' — ignorado';
  } else if(estado==='bloqueado_tendencia'){
    box.className += ' bloq';
    const desc = tipo==='alta' ? 'CALL bloqueado (Preço abaixo da Média)' : 'PUT bloqueado (Preço acima da Média)';
    box.textContent = '⛔ ' + desc + ' — Contra a tendência!';
  } else {
    box.textContent = '🔍 Monitorando tendências e toques nas bandas...';
  }
}

function atualizarStopMovel(sl){
  document.getElementById('badgeMovel').style.display='block';
  document.getElementById('slVal').textContent = parseFloat(sl).toFixed(2);
}

function atualizarStatus(m, c){ mostrar(m, c); }

function encerrarPorStop(msg){
  ligado=false;
  const btn=document.getElementById('btnPlay');
  btn.textContent='▶ INICIAR ROBÔ';
  btn.classList.remove('btn-red');
  mostrar(msg, msg.includes('WIN')?'sucesso':'erro');
}

function resetarSessao(){
  document.getElementById('vSessao').textContent  ='+$0.00';
  document.getElementById('vTrades').textContent  ='0';
  document.getElementById('vWins').textContent    ='0';
  document.getElementById('vLosses').textContent  ='0';
  document.getElementById('vWR').textContent      ='0%';
}

function mostrar(msg, cls){
  document.querySelectorAll('#resultado').forEach(r=>{
    r.style.display='block'; r.className=cls; r.textContent=msg;
  });
}
</script>
</body>
</html>
"""

# ==============================================================================
# MAIN
# ==============================================================================
if __name__ == '__main__':
    bridge = API_Bridge()
    window = webview.create_window(
        title     = 'VSR Bollinger Engolfo — IQ Option',
        html      = HTML_INTERFACE,
        js_api    = bridge,
        width     = 400,
        height    = 750,
        resizable = False
    )
    webview.start()