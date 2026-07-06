import os
import time
import json
import logging
import sys
from datetime import datetime
from iqoptionapi.stable_api import IQ_Option

# ==============================================================================
# 🎛️ COCKPIT DE CONFIGURAÇÕES EDITÁVEIS (LINHAS INICIAIS DO ARQUIVO)
# ==============================================================================
TIPO_CONTA          = "PRACTICE"  # Opções: "PRACTICE" ou "REAL"
VALOR_ENTRADA       = 10.0         # VALOR DA SUA ENTRADA
PERDA_MAXIMA_SESSAO = 50.0        # Limite de perda por sessão antes do descanso
STOP_WIN_DIA        = 150.0        # Meta de lucro bruto acumulado no dia para fechar o bot

# --- CONFIGURAÇÃO DO MARTINGALE (GALE) ---
USAR_GALE           = True        # True = Ativado | False = Desativado (Mão Fixa)
QTD_GALES           = 1           # Quantidade máxima de gales por sinal
FATOR_GALE          = 2.2         # Multiplicador do valor no próximo Gale

# --- FILTROS DE SEGURANÇA ---
LIMITE_LOSS_SEGUIDOS = 3          # Quantidade de derrotas seguidas para fechar o bot
TEMPO_DESCANSO_STOP  = 0          # Tempo de espera em minutos após bater Stop Móvel

# --- 🗓️ LISTA COMPLETA DE SINAIS PROGRAMADOS (EXECUÇÃO DIRETA SEM FILTROS) ---
LISTA_SINAIS = [
    {"horario": "01:20", "ativo": "USDCHF-OTC", "direcao": "call"},
    {"horario": "01:50", "ativo": "GBPUSD-OTC", "direcao": "call"},
    {"horario": "02:00", "ativo": "GBPUSD",     "direcao": "call"},
    {"horario": "02:35", "ativo": "USDCAD",     "direcao": "call"},
    {"horario": "02:55", "ativo": "GBPUSD-OTC", "direcao": "call"},
    {"horario": "03:00", "ativo": "USDCHF-OTC", "direcao": "call"},
    {"horario": "04:15", "ativo": "GBPUSD",     "direcao": "call"},
    {"horario": "04:30", "ativo": "USDCHF-OTC", "direcao": "call"},
    {"horario": "06:15", "ativo": "USDCAD",     "direcao": "call"},
    {"horario": "06:35", "ativo": "USDCHF-OTC", "direcao": "put"},
    {"horario": "06:50", "ativo": "USDCHF-OTC", "direcao": "put"},
    {"horario": "07:10", "ativo": "GBPUSD-OTC", "direcao": "call"},
    {"horario": "10:55", "ativo": "EURGBP-OTC", "direcao": "put"},
    {"horario": "12:10", "ativo": "EURUSD-OTC", "direcao": "call"},
    {"horario": "12:15", "ativo": "EURGBP-OTC", "direcao": "call"},
    {"horario": "13:25", "ativo": "USDCAD",     "direcao": "put"},
    {"horario": "14:35", "ativo": "EURGBP-OTC", "direcao": "call"},
    {"horario": "18:10", "ativo": "EURUSD-OTC", "direcao": "put"},
    {"horario": "18:20", "ativo": "GBPUSD-OTC", "direcao": "put"},
    {"horario": "19:05", "ativo": "GBPUSD-OTC", "direcao": "call"}
]
# ==============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
log = logging.getLogger("bot_sinais_puros_agendados")
logging.getLogger("iqoptionapi").setLevel(logging.ERROR)

CONFIG_FILE = "config_gerenciador.json"

def carregar_config():
    if not os.path.exists(CONFIG_FILE):
        log.error(f"Arquivo {CONFIG_FILE} não encontrado!")
        sys.exit(1)
    with open(CONFIG_FILE, encoding="utf-8") as f:
        return json.load(f)

class RoboSessaoDireto:
    def __init__(self, cfg):
        self.cfg = cfg
        self.Iq = None
        self.saldo_acumulado_dia = 0.0  
        self.rendimento_sessao = 0.0  
        self.maior_rendimento_atingido = 0.0  
        self.stop_movel_sessao = -PERDA_MAXIMA_SESSAO  
        self.derrotas_seguidas = 0

    def conectar(self):
        email = self.cfg["iq_option"]["email"]
        senha = self.cfg["iq_option"]["password"]
        
        log.info(f"Conectando à IQ Option (Conta Configurada: {TIPO_CONTA})...")
        self.Iq = IQ_Option(email, senha)
        status, reason = self.Iq.connect()
        
        if status:
            self.Iq.change_balance(TIPO_CONTA)
            self.mostrar_painel_boas_vindas()
            return True
        else:
            log.error(f"❌ Falha crítica ao conectar: {reason}")
            return False

    def mostrar_painel_boas_vindas(self):
        print("\n" + "="*60)
        log.info(f"✅ CONECTADO COM SUCESSO!")
        log.info(f"📊 [SALDO ACUMULADO DO DIA] -> ** ${self.saldo_acumulado_dia:.2f} / ${STOP_WIN_DIA:.2f} **")
        log.info(f"🛡️ [STOP LOSS MÓVEL ATUAL]   -> A sessão reinicia se cair para: ** ${self.stop_movel_sessao:.2f} **")
        log.info(f"📅 [Modo Atual]: Execução Direta por Agendamento ({len(LISTA_SINAIS)} ordens carregadas)")
        print("="*60 + "\n")

    def resetar_parametros_sessao(self):
        self.rendimento_sessao = 0.0
        self.maior_rendimento_atingido = 0.0
        self.stop_movel_sessao = -PERDA_MAXIMA_SESSAO
        self.derrotas_seguidas = 0

    def executar_sinal(self, ativo, direcao):
        valor_operacao = VALOR_ENTRADA
        gale_atual = 0
        
        while gale_atual <= QTD_GALES:
            try:
                saldo_antes = float(self.Iq.get_balance())
            except Exception:
                log.error("Erro ao verificar saldo pré-operação.")
                return

            if gale_atual == 0:
                log.info(f"🚀 [ENTRADA DISPARADA] Ativo {ativo} -> {direcao.upper()} (Sem Filtros)")
                log.info(f"📐 Valor: ${valor_operacao:.2f}")
            else:
                log.info(f"🔄 Executando Martingale {gale_atual} -> Valor recalculado: ${valor_operacao:.2f}")

            try:
                ok, id_ordem = self.Iq.buy(valor_operacao, ativo, direcao, 1)
            except Exception as e:
                log.error(f"Erro ao tentar disparar ordem na corretora: {e}")
                return

            if not ok or id_ordem is None:
                log.warning("❌ A corretora recusou a abertura desta ordem.")
                return

            log.info(f"⚡ Ordem aceita! ID: {id_ordem}. Acompanhando expiração...")
            
            tempo_total = 60
            while tempo_total > 0:
                time.sleep(10)
                tempo_total -= 10

            time.sleep(3)  

            try:
                saldo_depois = float(self.Iq.get_balance())
                venda_retorno = saldo_depois - saldo_antes
            except Exception as e:
                log.error(f"Erro ao computar saldo pós-operação: {e}")
                return

            print("\n" + "#"*60)
            if venda_retorno > 0:
                self.derrotas_seguidas = 0
                self.rendimento_sessao += venda_retorno
                self.saldo_acumulado_dia += venda_retorno  
                
                log.info(f"🎉 Resultado: WIN ✅ (+${venda_retorno:.2f})")
                
                if self.rendimento_sessao > self.maior_rendimento_atingido:
                    self.maior_rendimento_atingido = self.rendimento_sessao
                    self.stop_movel_sessao = self.maior_rendimento_atingido - PERDA_MAXIMA_SESSAO
                    log.info(f"🚀 O PLACAR SUBIU! Stop Loss Móvel recalculado.")
                
                self.mostrar_painel_sessao()
                self.checar_trava_seguranca()
                break
            else:
                self.rendimento_sessao -= valor_operacao
                self.saldo_acumulado_dia -= valor_operacao  
                log.info(f"❌ Resultado: LOSS (-${valor_operacao:.2f})")
                
                if not USAR_GALE or gale_atual == QTD_GALES:
                    self.derrotas_seguidas += 1
                    log.warning(f"⚠️ Alerta: {self.derrotas_seguidas}/{LIMITE_LOSS_SEGUIDOS} derrotas seguidas globais.")
                    self.mostrar_painel_sessao()
                    self.checar_trava_seguranca()
                    break
                else:
                    valor_operacao = round(valor_operacao * FATOR_GALE, 2)
                    gale_atual += 1
                    print("#"*60 + "\n")

    def mostrar_painel_sessao(self):
        log.info(f"📊 [SALDO DA SESSÃO ATUAL]   -> ** {self.rendimento_sessao:+.2f} **")
        log.info(f"🛡️ [TRAVA DO STOP MÓVEL]     -> Limite de quebra da sessão: ** {self.stop_movel_sessao:+.2f} **")
        log.info(f"💰 [SALDO REAL DO DIA]       -> ** {self.saldo_acumulado_dia:+.2f} / ${STOP_WIN_DIA:.2f} **")
        print("#"*60 + "\n")

    def checar_trava_seguranca(self):
        if self.saldo_acumulado_dia >= STOP_WIN_DIA:
            print("\n" + "🟢"*20)
            log.info(f"🎯 META DIÁRIA ATINGIDA (STOP WIN)! Retorno Total: +${self.saldo_acumulado_dia:.2f}")
            log.info("Desligando o robô para proteger o seu lucro. Volte amanhã!")
            print("🟢"*20 + "\n")
            sys.exit(0)

        if self.derrotas_seguidas >= LIMITE_LOSS_SEGUIDOS:
            log.error(f"🛑 STOP LOSS CRÍTICO POR QUANTIDADE ATINGIDO!")
            sys.exit(0)

        if self.rendimento_sessao <= self.stop_movel_sessao:
            print("\n" + "🛑"*20)
            log.warning(f"⚠️ STOP LOSS MÓVEL DE SESSÃO ATINGIDO!")
            time.sleep(TEMPO_DESCANSO_STOP * 60)
            self.resetar_parametros_sessao()
            self.mostrar_painel_boas_vindas()

    def rodar(self):
        if not self.conectar():
            return

        log.info("🤖 Bot de Sinais Diretos Iniciado. Monitorando relógio para entradas...")
        
        while True:
            try:
                if self.Iq and not self.Iq.check_connect():
                    log.warning("⚠️ Conexão perdida com a corretora! Tentando reestabelecer em 5 segundos...")
                    time.sleep(5)
                    if self.conectar():
                        log.info("♻️ Conexão reestabelecida com sucesso. Voltando ao monitoramento.")
                    continue

                agora = datetime.now()
                segundo_atual = agora.second

                # Dispara exatamente 2 segundos antes de virar o minuto (delay compensado)
                if segundo_atual == 58:
                    proximo_minuto = (agora.minute + 1) % 60
                    proxima_hora = agora.hour if proximo_minuto != 0 else (agora.hour + 1) % 24
                    horario_conferencia = f"{proxima_hora:02d}:{proximo_minuto:02d}"

                    for sinal in LISTA_SINAIS:
                        if sinal["horario"] == horario_conferencia:
                            log.info(f"⏰ Horário atingido ({sinal['horario']}). Executando sinal para {sinal['ativo']}...")
                            self.executar_sinal(sinal["ativo"], sinal["direcao"])
                            time.sleep(5)
                            break
                
                time.sleep(1)
                
            except KeyboardInterrupt:
                log.info("🛑 Execução interrompida manualmente.")
                break
            except Exception as e:
                log.error(f"Erro detectado no loop de execução: {e}")
                log.info("Tentando recuperar o loop em 10 segundos...")
                time.sleep(10)

if __name__ == "__main__":
    config = carregar_config()
    robo = RoboSessaoDireto(config)
    robo.rodar()