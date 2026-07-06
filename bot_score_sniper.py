import os
import time
import json
import logging
import sys
from datetime import datetime
from iqoptionapi.stable_api import IQ_Option

# ==============================================================================
# 🎛️ COCKPIT DE CONFIGURAÇÃO - SNIPER M5 SINGLE ASSET
# ==============================================================================
TIPO_CONTA          = "PRACTICE"    # "PRACTICE" ou "REAL"
VALOR_ENTRADA       = 10.0
SCORE_MINIMO        = 8             # Pontuação mínima para ativar o gatilho

# --- 🎯 PARIDADE ÚNICA (Foco total para evitar bugs) ---
ATIVO_UNICO         = "EURUSD-OTC"  

# --- 🎯 GERENCIAMENTO FINANCEIRO AVANÇADO ---
META_LUCRO_DIARIO   = 50.0          # 💰 STOP WIN DIÁRIO
PERDA_MAXIMA_SESSAO = 20.0          # 🛡️ STOP LOSS MÓVEL (Distância do topo)

# --- CONFIGURAÇÃO DO MARTINGALE (GALE) ---
USAR_GALE           = True          
QTD_GALES           = 1             
FATOR_GALE          = 2.0           
# ==============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
log = logging.getLogger("sniper_m5_single")
logging.getLogger("iqoptionapi").setLevel(logging.ERROR)

CONFIG_FILE = "config_gerenciador.json"

def carregar_config():
    if not os.path.exists(CONFIG_FILE):
        log.error(f"Arquivo {CONFIG_FILE} não encontrado!")
        sys.exit(1)
    with open(CONFIG_FILE, encoding="utf-8") as f:
        return json.load(f)

class SniperM5Single:
    def __init__(self, cfg):
        self.cfg = cfg
        self.Iq = None
        self.saldo_acumulado_dia = 0.0  
        self.rendimento_sessao = 0.0  
        self.maior_rendimento_atingido = 0.0  
        self.stop_movel_sessao = -PERDA_MAXIMA_SESSAO

    def conectar(self):
        email = self.cfg["iq_option"]["email"]
        senha = self.cfg["iq_option"]["password"]
        log.info(f"Conectando Sniper M5 no ativo {ATIVO_UNICO} ({TIPO_CONTA})...")
        self.Iq = IQ_Option(email, senha)
        status, reason = self.Iq.connect()
        if status:
            self.Iq.change_balance(TIPO_CONTA)
            log.info("✅ Conexão estabelecida com sucesso!")
            
            log.info(f"📡 Iniciando Streaming dedicado para {ATIVO_UNICO}...")
            self.Iq.start_candles_stream(ATIVO_UNICO, 300, 10)
            time.sleep(1)
            log.info("✅ Canal de dados sincronizado e estável!")
            return True
        log.error(f"❌ Falha na conexão: {reason}")
        return False

    def checar_trava_seguranca(self):
        if self.saldo_acumulado_dia >= META_LUCRO_DIARIO:
            print("\n" + "🏆"*20)
            log.info(f"🎉 STOP WIN ATINGIDO! Saldo do dia: +${self.saldo_acumulado_dia:.2f}")
            print("🏆"*20 + "\n")
            sys.exit(0)

        if self.rendimento_sessao <= self.stop_movel_sessao:
            print("\n" + "🛑"*20)
            log.error(f"⚠️ STOP LOSS MÓVEL ATINGIDO! Rendimento: ${self.rendimento_sessao:.2f} (Limite: ${self.stop_movel_sessao:.2f})")
            print("🛑"*20 + "\n")
            sys.exit(0)

    def calcular_score_e_gatilho(self):
        try:
            velas_stream = self.Iq.get_realtime_candles(ATIVO_UNICO, 300)
            if not velas_stream or len(velas_stream) < 2:
                return 0, "NEUTRO", "Carregando Buffer..."
            
            timestamps_ordenados = sorted(list(velas_stream.keys()))
            v_anterior = velas_stream[timestamps_ordenados[-2]]
            
            abertura = float(v_anterior['open'])
            fechamento = float(v_anterior['close'])
            maxima = float(v_anterior['max'])
            minima = float(v_anterior['min'])
            
            cor = "VERDE" if fechamento > abertura else "VERMELHA" if fechamento < abertura else "DOJI"
            corpo = abs(fechamento - abertura)
            pavio_superior = maxima - max(abertura, fechamento)
            pavio_inferior = min(abertura, fechamento) - minima
            
            score_call = 0
            score_put = 0
            
            if cor == "VERDE":
                score_call += 4
            elif cor == "VERMELHA":
                score_put += 4
                
            gatilho = "Nenhum"
            direcao = "NEUTRO"
            
            # --- 🎯 FILTROS DE PRICE ACTION E LÓGICA DO PREÇO ---
            if corpo > 0 and (pavio_superior / corpo) < 0.1 and (pavio_inferior / corpo) < 0.1:
                gatilho = "MARUBOZU (Força de Vela)"
                if cor == "VERDE":
                    score_call += 4
                    direcao = "CALL"
                else:
                    score_put += 4
                    direcao = "PUT"
            
            elif cor == "VERDE" and pavio_inferior > (corpo * 2):
                gatilho = "REJEIÇÃO / PULLBACK (Pavio Inferior)"
                score_call += 4
                direcao = "CALL"
            elif cor == "VERMELHA" and pavio_superior > (corpo * 2):
                gatilho = "REJEIÇÃO / PULLBACK (Pavio Superior)"
                score_put += 4
                direcao = "PUT"
                
            elif (cor == "VERDE" and pavio_inferior == 0) or (cor == "VERMELHA" and pavio_superior == 0):
                gatilho = "VELA DE COMANDO (Primeiro Registro)"
                if cor == "VERDE":
                    score_call += 3
                    direcao = "CALL"
                else:
                    score_put += 3
                    direcao = "PUT"
            
            score_final = score_call if direcao == "CALL" else score_put if direcao == "PUT" else 0
            return score_final, direcao, gatilho

        except Exception:
            return 0, "NEUTRO", "Aguardando Vela"

    def emitir_relatorio_escaneamento(self, score, direcao, gatilho):
        print("\n" + "="*95)
        print(f"📊 MONITOR SNIPER SINGLE — MEIO DA VELA — {datetime.now().strftime('%H:%M:%S')}")
        print("-"*95)
        print(f"💰 DIA: ${self.saldo_acumulado_dia:+.2f} / Meta: ${META_LUCRO_DIARIO:.2f} | 🛡️ SESSÃO: {self.rendimento_sessao:+.2f} (Stop Móvel: {self.stop_movel_sessao:+.2f})")
        print("="*95)
        status = f"{score} PTS" if score >= SCORE_MINIMO else f"{score} pts"
        print(f"{ATIVO_UNICO:<15} | {status:<7} | {direcao:<13} | {gatilho:<30}")
        print("="*95)

    def executar_operacao_mestre(self, score, direcao, gatilho):
        print("\n" + "🎯"*15)
        log.info(f"🏹 CONFLUÊNCIA CRÍTICA: EXECUTANDO ENTRADA")
        log.info(f"💎 Ativo: {ATIVO_UNICO} | Score: {score} PTS")
        log.info(f"⚡ Gatilho: {gatilho} | Operação: {direcao}")
        print("🎯"*15 + "\n")
        
        valor_operacao = VALOR_ENTRADA
        gale_atual = 0
        
        while gale_atual <= QTD_GALES:
            try:
                saldo_antes = float(self.Iq.get_balance())
            except Exception:
                log.error("Erro ao verificar saldo inicial.")
                return

            if gale_atual > 0:
                log.info(f"🔄 Martingale {gale_atual} -> Novo Valor: ${valor_operacao:.2f}")

            try:
                ok, id_ordem = self.Iq.buy(valor_operacao, ATIVO_UNICO, direcao.lower(), 5)
            except Exception as e:
                log.error(f"Erro de execução na API: {e}")
                return

            if not ok or id_ordem is None:
                log.warning("❌ Ordem não aceita pela corretora.")
                return

            log.info(f"⚡ Ordem aceita! ID: {id_ordem}. Aguardando fechamento da vela M5...")
            time.sleep(303) 

            try:
                saldo_depois = float(self.Iq.get_balance())
                resultado_financeiro = saldo_depois - saldo_antes
            except Exception:
                log.error("Erro ao computar saldo final.")
                return

            print("\n" + "#"*60)
            if resultado_financeiro > 0:
                self.rendimento_sessao += resultado_financeiro
                self.saldo_acumulado_dia += resultado_financeiro
                log.info(f"🎉 Resultado: WIN ✅ (+${resultado_financeiro:.2f})")
                
                if self.rendimento_sessao > self.maior_rendimento_atingido:
                    self.maior_rendimento_atingido = self.rendimento_sessao
                    self.stop_movel_sessao = self.maior_rendimento_atingido - PERDA_MAXIMA_SESSAO
                    log.info(f"🚀 Stop Loss Móvel recalculado e protegido no topo: ${self.stop_movel_sessao:+.2f}")
                
                self.checar_trava_seguranca()
                print("#"*60 + "\n")
                break
            else:
                self.rendimento_sessao -= valor_operacao
                self.saldo_acumulado_dia -= valor_operacao
                log.info(f"❌ Resultado: LOSS (-${valor_operacao:.2f})")
                
                self.checar_trava_seguranca()
                
                if not USAR_GALE or gale_atual == QTD_GALES:
                    print("#"*60 + "\n")
                    break
                else:
                    valor_operacao = round(valor_operacao * FATOR_GALE, 2)
                    gale_atual += 1
                    print("#"*60 + "\n")

    def rodar_escaner(self):
        if not self.conectar():
            return

        ultimo_minuto_relatorio = -1
        log.info(f"🤖 Sniper M5 Single ativo com foco exclusivo em: {ATIVO_UNICO}")

        while True:
            try:
                agora_dt = datetime.now()
                minuto_atual = agora_dt.minute
                segundo_atual = agora_dt.second
                
                # --- 📊 RELATÓRIO DO MEIO DA VELA (Minutos terminados em 2 ou 7) ---
                restante = minuto_atual % 5
                if (restante == 2 or restante == 7) and segundo_atual == 0:
                    if minuto_atual != ultimo_minuto_relatorio:
                        score, direcao, gatilho = self.calcular_score_e_gatilho()
                        self.emitir_relatorio_escaneamento(score, direcao, gatilho)
                        ultimo_minuto_relatorio = minuto_atual

                # --- 🎯 GATILHO DE ENTRADA: EXATAMENTE NA VIRADA DE M5 ---
                if (minuto_atual % 5 == 4) and (segundo_atual == 58):
                    log.info(f"⏰ Virada de M5! Verificando métricas para {ATIVO_UNICO}...")
                    
                    score, direcao, gatilho = self.calcular_score_e_gatilho()
                    if score >= SCORE_MINIMO and direcao != "NEUTRO":
                        self.executar_operacao_mestre(score, direcao, gatilho)
                    else:
                        log.warning(f"⚠️ Filtro de Entrada: Condições incompletas no ativo ({score} pts). Ordem abortada.")
                    
                    time.sleep(5)
                
                time.sleep(0.5)

            except KeyboardInterrupt:
                log.info("🛑 Execução encerrada manualmente.")
                break
            except Exception as e:
                log.error(f"Erro no loop principal: {e}")
                time.sleep(5)

if __name__ == "__main__":
    config = carregar_config()
    sniper = SniperM5Single(config)
    sniper.rodar_escaner()