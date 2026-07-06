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
PERDA_MAXIMA_SESSAO = 11.0        # Limite de perda por sessão antes do descanso
STOP_WIN_DIA        = 50.0        # Meta de lucro bruto acumulado no dia para fechar o bot

# --- CESTA DOS ATIVOS PARA VARREDURA (O primeiro que der sinal válido entra) ---
LISTA_ATIVOS        = ["EURUSD-OTC", "GBPUSD-OTC", "EURGBP-OTC", "EURJPY-OTC"]

# --- CONFIGURAÇÃO DO MARTINGALE (GALE) ---
USAR_GALE           = True        # True = Ativado | False = Desativado (Mão Fixa)
QTD_GALES           = 1           # Quantidade máxima de gales por sinal
FATOR_GALE          = 1.2         # Multiplicador do valor no próximo Gale

# --- FILTROS DE SEGURANÇA E AUTO-RESET ---
LIMITE_LOSS_SEGUIDOS = 3          # Quantidade de derrotas seguidas para fechar o bot
TEMPO_DESCANSO_STOP  = 15          # Tempo de espera em minutos após bater Stop Móvel

# --- CONFIGURAÇÃO DA MÉDIA MÓVEL (CONTRA-TENDÊNCIA) ---
PERIODO_MEDIA        = 9      # Período da Média Móvel para filtro
# ==============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
log = logging.getLogger("bot_mhi_puro_contra_tendencia")
logging.getLogger("iqoptionapi").setLevel(logging.ERROR)

CONFIG_FILE = "config_gerenciador.json"

def carregar_config():
    if not os.path.exists(CONFIG_FILE):
        log.error(f"Arquivo {CONFIG_FILE} não encontrado!")
        sys.exit(1)
    with open(CONFIG_FILE, encoding="utf-8") as f:
        return json.load(f)

class RoboSessaoMHIPuro:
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
        log.info(f"🎯 [Estratégia]: MHI 10 Velas M1 + Filtro SMA {PERIODO_MEDIA} [ESTRITAMENTE CONTRA-TENDÊNCIA]")
        print("="*60 + "\n")

    def resetar_parametros_sessao(self):
        self.rendimento_sessao = 0.0
        self.maior_rendimento_atingido = 0.0
        self.stop_movel_sessao = -PERDA_MAXIMA_SESSAO
        self.derrotas_seguidas = 0

    def calcular_sma100_e_validar_contra(self, ativo, direcao_mhi):
        """
        Calcula a SMA 100 e valida se a operação é CONTRA a tendência principal.
        """
        try:
            velas_tendencia = self.Iq.get_candles(ativo, 60, PERIODO_MEDIA + 5, time.time())
        except Exception as e:
            log.error(f"Erro ao obter velas para Média Móvel no ativo {ativo}: {e}")
            return False

        if not velas_tendencia or isinstance(velas_tendencia, dict) or len(velas_tendencia) < PERIODO_MEDIA:
            log.warning(f"⚠️ Histórico insuficiente para calcular SMA {PERIODO_MEDIA} no ativo {ativo}.")
            return False

        fechamentos = [float(v["close"]) for v in velas_tendencia[-PERIODO_MEDIA:]]
        sma_100 = sum(fechamentos) / len(fechamentos)
        preco_atual = float(velas_tendencia[-1]["close"])

        # Lógica Invertida: Operar SOMENTE Contra a Tendência
        if direcao_mhi == "call" and preco_atual > sma_100:
            log.info(f"⏳ Filtro SMA{PERIODO_MEDIA}: CALL bloqueado. Preço (${preco_atual:.5f}) está acima da média (${sma_100:.5f}) - Tendência de Alta.")
            return False
        elif direcao_mhi == "put" and preco_atual < sma_100:
            log.info(f"⏳ Filtro SMA{PERIODO_MEDIA}: PUT bloqueado. Preço (${preco_atual:.5f}) está abaixo da média (${sma_100:.5f}) - Tendência de Baixa.")
            return False

        log.info(f"🎯 Filtro SMA{PERIODO_MEDIA} APROVADO! Operação contra a tendência confirmada (Preço: ${preco_atual:.5f} | Média: ${sma_100:.5f})")
        return True

    def processar_ativos_e_filtrar(self):
        for ativo in LISTA_ATIVOS:
            try:
                velas = self.Iq.get_candles(ativo, 60, 10, time.time())
            except Exception as e:
                log.error(f"Erro ao obter velas do ativo {ativo}: {e}")
                continue

            if not velas or isinstance(velas, dict) or len(velas) < 10:
                continue

            calls = 0
            puts = 0

            for v in velas:
                abertura = float(v["open"])
                fechamento = float(v["close"])
                if fechamento > abertura:
                    calls += 1
                elif fechamento < abertura:
                    puts += 1

            if calls == puts:
                log.info(f"📋 Ativo: {ativo:<12} | CALLS: {calls} | PUTS: {puts} | Empate (Sem Operação)")
                continue 

            direcao_minoria = "call" if calls < puts else "put"
            
            log.info(f"💎 Sinal MHI Encontrado! Ativo: {ativo:<12} | CALLS: {calls} | PUTS: {puts} | Direção MHI: {direcao_minoria.upper()}")
            
            # --- Aplicação do Filtro Contra a Tendência ---
            if self.calcular_sma100_e_validar_contra(ativo, direcao_minoria):
                return ativo, direcao_minoria

        log.warning("⚠️ Varredura terminada: Nenhum sinal passou pelo filtro de Contra-Tendência ou ocorreu empate nos ativos.")
        return None, None

    def ejecutar_sinal(self, ativo, direcao):
        valor_operacao = VALOR_ENTRADA
        gale_atual = 0
        
        while gale_atual <= QTD_GALES:
            try:
                saldo_antes = float(self.Iq.get_balance())
            except Exception:
                log.error("Erro ao verificar saldo pré-operação.")
                return

            if gale_atual == 0:
                log.info(f"🚀 [ENTRADA CONTRA-TENDÊNCIA] Executando no ativo {ativo} -> {direcao.upper()}")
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
        log.info(f"💰 [SALDO REAL DO DIA]        -> ** {self.saldo_acumulado_dia:+.2f} / ${STOP_WIN_DIA:.2f} **")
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

        log.info(f"🤖 Monitoramento MHI + SMA100 (Contra-Tendência) iniciado. Aguardando...")
        
        while True:
            try:
                if self.Iq and not self.Iq.check_connect():
                    log.warning("⚠️ Conexão perdida com a corretora! Tentando reestabelecer em 5 segundos...")
                    time.sleep(5)
                    if self.conectar():
                        log.info("♻️ Conexão reestabelecida com sucesso. Voltando ao monitoramento.")
                    continue

                agora = datetime.now()
                
                if (agora.minute % 5 == 4) and agora.second == 58:
                    log.info(f"🔍 Analisando quadrante e filtrando contra-tendência para entrada imediata ({agora.hour:02d}:{agora.minute:02d})...")
                    ativo_escolhido, direcao = self.processar_ativos_e_filtrar()
                    
                    if ativo_escolhido and direcao:
                        self.executar_sinal(ativo_escolhido, direcao)
                    
                    time.sleep(5)  
                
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
    robo = RoboSessaoMHIPuro(config)
    robo.rodar()