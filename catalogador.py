import time
from datetime import datetime
from iqoptionapi.stable_api import IQ_Option

# ==============================================================================
# CONFIGURAÇÕES DO CATALOGADOR SEGURO (EDITÁVEL)
# ==============================================================================
DIAS_DE_HISTORICO = 15      # O robô buscará o máximo possível dentro desse limite
ASSERTIVIDADE_MINIMA = 85.0 # Porcentagem mínima de acerto (ex: 85.0)
MINIMO_DE_SINAIS = 20       # Quantidade exata de sinais que você precisa

ATIVOS_PARA_ANALISAR = [
    "EURUSD-OTC", "GBPUSD-OTC", 
    "NZDUSD-OTC", "EURGBP-OTC", "EURJPY-OTC",
    "GBPJPY-OTC", "USDJPY-OTC",
]
# ==============================================================================

print("=== INICIANDO CATALOGADOR HISTÓRICO SEGURO ===")
API = IQ_Option("antonyo.mello@gmail.com", "16253411Ac#") 
status, reason = API.connect()

if not status:
    print(f"Erro ao conectar: {reason}")
    exit()

print("Conectado com sucesso! Iniciando extração de dados disponíveis...")

lista_geral_sinais = []
MINUTOS_BLOCO = 15 
# Total máximo teórico de velas para o período estipulado
total_velas_necessarias = (DIAS_DE_HISTORICO * 24 * 60) // 5

for ativo in ATIVOS_PARA_ANALISAR:
    print(f"\n--------------------------------------------------")
    print(f"Coletando dados de: {ativo}...")
    
    if not API.check_connect():
        API.connect()
        time.sleep(2)
        
    velas = []
    ultimo_timestamp = time.time()
    
    # Busca blocos de velas de forma controlada
    while len(velas) < total_velas_necessarias:
        qtd_puxar = min(1000, total_velas_necessarias - len(velas))
        print(f" -> Baixando bloco... ({len(velas)} velas coletadas)")
        
        try:
            # Usa o método oficial, mas tratando o retorno vazios do OTC
            novas_velas = API.get_candles(ativo, 300, qtd_puxar, ultimo_timestamp)
            
            # Se a corretora não tiver mais dados desse período do passado, paramos por aqui
            if not novas_velas or not isinstance(novas_velas, list) or len(novas_velas) == 0:
                print(" -> Limite de histórico do servidor atingido para este ativo.")
                break
                
            novas_velas = sorted(novas_velas, key=lambda x: x['from'])
            ultimo_timestamp = novas_velas[0]['from'] - 1
            velas = novas_velas + velas
            
            # Se o bloco retornado for menor do que pedimos, significa que o histórico acabou
            if len(novas_velas) < qtd_puxar:
                print(" -> Fim dos dados disponíveis no servidor.")
                break
                
        except Exception:
            print(" -> Instabilidade no par. Finalizando coleta deste ativo...")
            break
            
        time.sleep(1.5) # Intervalo anti-bloqueio

    if not velas or len(velas) < 30:
        print(f" -> [Ignorado] Sem dados suficientes para analisar {ativo}.")
        continue
        
    print(f" -> Sucesso! {len(velas)} velas obtidas. Calculando assertividade MHI...")
    
    horarios_stats = {}
    i = 0
    while i < len(velas) - 5:
        v1, v2, v3 = velas[i], velas[i+1], velas[i+2]
        t1 = datetime.fromtimestamp(v1['from'])
        
        if t1.minute % MINUTOS_BLOCO == 0:
            c1 = 'g' if v1['close'] > v1['open'] else ('r' if v1['close'] < v1['open'] else 'd')
            c2 = 'g' if v2['close'] > v2['open'] else ('r' if v2['close'] < v2['open'] else 'd')
            c3 = 'g' if v3['close'] > v3['open'] else ('r' if v3['close'] < v3['open'] else 'd')
            
            if 'd' in [c1, c2, c3]: 
                i += 3
                continue
                
            cores = [c1, c2, c3]
            minoria = 'g' if cores.count('g') < cores.count('r') else 'r'
            direcao_sinal = "CALL" if minoria == 'g' else "PUT"
            
            t_entrada = datetime.fromtimestamp(velas[i+3]['from'])
            horario_str = t_entrada.strftime("%H:%M")
            
            if horario_str not in horarios_stats:
                horarios_stats[horario_str] = {"win": 0, "total": 0, "direcao": direcao_sinal}
            
            v_resultado = velas[i+3]
            c_res = 'g' if v_resultado['close'] > v_resultado['open'] else ('r' if v_resultado['close'] < v_resultado['open'] else 'd')
            
            deu_win = False
            if c_res == minoria:
                deu_win = True
            else:
                v_gale = velas[i+4]
                c_gale = 'g' if v_gale['close'] > v_gale['open'] else ('r' if v_gale['close'] < v_gale['open'] else 'd')
                if c_gale == minoria:
                    deu_win = True
            
            if deu_win:
                horarios_stats[horario_str]["win"] += 1
            horarios_stats[horario_str]["total"] += 1
            i += 3
        else:
            i += 1
            
    for hor, dados in horarios_stats.items():
        if dados["total"] > 0:
            pct = (dados["win"] / dados["total"]) * 100
            if pct >= ASSERTIVIDADE_MINIMA:
                lista_geral_sinais.append({
                    "ativo": ativo,
                    "horario": hor,
                    "direcao": dados["direcao"],
                    "assertividade": pct
                })

# Ordena a lista global colocando as maiores assertividades no topo
lista_geral_sinais = sorted(lista_geral_sinais, key=lambda x: x['assertividade'], reverse=True)

# Filtra para obter o número exato de sinais requisitados
sinais_filtrados = lista_geral_sinais[:MINIMO_DE_SINAIS]
sinais_filtrados = sorted(sinais_filtrados, key=lambda x: x['horario'])

# Grava o arquivo final pronto para colar no outro robô
with open("sinais_mhi.txt", "w") as f:
    for sinal in sinais_filtrados:
        f.write(f"M5;{sinal['ativo']};{sinal['horario']};{sinal['direcao']}\n")

print("\n==================================================")
print(f" CATALOGAÇÃO FINALIZADA COM SUCESSO!")
print(f" Foram filtrados os {len(sinais_filtrados)} melhores sinais gerais.")
print(" Abra o arquivo 'sinais_mhi.txt' para copiar sua lista!")
print("==================================================")