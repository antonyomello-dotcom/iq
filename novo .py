import time
import sys
from datetime import datetime
from iqoptionapi.stable_api import IQ_Option

# =====================================================================
# CONFIGURAÇÕES DO CÓDIGO MODELO ORIGINAL
# =====================================================================
API_EMAIL = "antonyo.mello@gmail.com"
API_PASSWORD = "16253411Ac#"
CONTA = "PRACTICE"          # "PRACTICE" ou "REAL"
PAR = "EURUSD-OTC"          # Ativo para operar
TIMEFRAME = 1               # Tempo da vela em minutos
VALOR_ENTRADA = 2.0         # Valor da operação
# =====================================================================

print("🔄 Conectando à rede da IQ Option...")
API = IQ_Option(API_EMAIL, API_PASSWORD)
API.connect()

time.sleep(3)

if not API.check_connect():
    print("\n❌ ERRO CRÍTICO: Falha na autenticação!")
    sys.exit()

print("✅ Login realizado e autenticado com sucesso!")

try:
    API.change_balance(CONTA)
    print(f"💰 Conta definida para: {CONTA}")
except AttributeError:
    print("❌ Erro ao definir conta.")
    sys.exit()

print("🚀 Bot Modelo Iniciado. Disparando em toda virada de vela...")

while True:
    try:
        segundos = float(datetime.now().strftime('%S.%f')[:5])
        minuto_atual = int(datetime.now().strftime('%M'))
        resto_minuto = minuto_atual % TIMEFRAME
        
        # Dispara exatamente no último segundo da vela
        if resto_minuto == (TIMEFRAME - 1) and segundos >= 59.0:
            
            # Puxa as velas para checar o fechamento
            candles = API.get_candles(PAR, TIMEFRAME * 60, 2, time.time())
            candles.reverse() 
            
            ultima_vela = candles[0]
            
            # Lógica Pura: Verde compra, Vermelha vende
            if ultima_vela['close'] > ultima_vela['open']:
                sinal = "call"
                print(f"\n🟢 Vela VERDE detectada! Enviando ordem de CALL...")
            else:
                sinal = "put"
                print(f"\n🔴 Vela VERMELHA detectada! Enviando ordem de PUT...")
            
            id_ordem = None
            
            # Execução com a ordem exata de parâmetros que a API exige:
            if "-OTC" in PAR or TIMEFRAME == 1:
                # O formato estrito que a biblioteca aceita é: (PAR, VALOR, SINAL)
                status, id_ordem = API.buy_digital(PAR, VALOR_ENTRADA, sinal)
            else:
                # Para binárias normais: (VALOR, PAR, SINAL, TIMEFRAME)
                id_ordem, status = API.buy(VALOR_ENTRADA, PAR, sinal, TIMEFRAME)
            
            if id_ordem and str(id_ordem).strip() != "-1":
                print(f"⏳ Operação executada com sucesso! ID: {id_ordem}")
            else:
                print("❌ A corretora recusou a ordem neste segundo.")
                
            # Evita cliques duplos na mesma virada de vela
            time.sleep(5)
            
        time.sleep(0.05)
        
    except KeyboardInterrupt:
        print("\n🛑 Processo interrompido manualmente pelo usuário.")
        break
    except Exception as e:
        print(f"⚠️ Erro inesperado capturado: {e}")
        time.sleep(2)