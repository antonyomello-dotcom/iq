import time
import os
from datetime import datetime, timedelta
import pandas as pd
import schedule
from iqoptionapi.stable_api import IQ_Option

# =====================================================================
# CONFIGURAÇÕES DE ACESSO
# =====================================================================
API_EMAIL = "antonyo.mello@gmail.com"  # <--- COLOQUE SEU E-MAIL AQUI
API_PASSWORD = "16253411Ac#"    # <--- COLOQUE SUA SENHA AQUI
TIPO_CONTA = "PRACTICE"  # "PRACTICE" ou "REAL"

class RoboCatalogadorQuant:
    def __init__(self, email, password):
        self.email = email
        self.password = password
        self.api = None
        self.paridades = ['EURUSD', 'GBPUSD', 'USDJPY', 'AUDUSD', 'USDCAD', 'EURGBP']
        self.arquivo_saida = "sinais_catalogados.txt"
        
    def conectar(self):
        """Estabelece conexão estável com a API da IQ Option."""
        print("[*] Conectando à API da IQ Option...")
        self.api = IQ_Option(self.email, self.password)
        check, reason = self.api.connect()
        if check:
            print("[+] Conexão estabelecida com sucesso!")
            self.api.change_balance(TIPO_CONTA)
            return True
        else:
            print(f"[-] Erro ao conectar: {reason}")
            return False

    def checar_conexao(self):
        """Garante que a API continua conectada antes das análises."""
        if not self.api or not self.api.check_connect():
            print("[!] Conexão perdida. Tentando reconectar...")
            return self.conectar()
        return True

    def obter_candles(self, ativo, timeframe_minutos, quantidade):
        """Puxa o histórico de velas tratando possíveis variações da API."""
        try:
            tf_segundos = timeframe_minutos * 60 
            candles = self.api.get_candles(ativo, tf_segundos, quantidade, int(time.time()))
            if candles:
                df = pd.DataFrame(candles)
                # Criamos colunas explícitas em string de hora para evitar falhas de fuso local
                df['horario_texto'] = df['from'].apply(lambda x: datetime.fromtimestamp(x).strftime('%H:%M'))
                df['hora_pura'] = df['from'].apply(lambda x: datetime.fromtimestamp(x).hour)
                return df
            return None
        except Exception as e:
            print(f"[-] Erro ao obter candles para {ativo}: {e}")
            return None

    def analisar_probabilidade_horaria(self, df_historico, hora_alvo):
        """MÓDULO 1: Catalogação Probabilística Filtrada por Hora Pura"""
        # Filtra comparando a hora extraída diretamente do timestamp Unix
        df_filtrado = df_historico[df_historico['hora_pura'] == hora_alvo].copy()
        
        if df_filtrado.empty:
            # Fallback de segurança: tenta pegar pela última hora registrada se a grade falhar
            ultima_hora_disponivel = df_historico['hora_pura'].iloc[-1]
            df_filtrado = df_historico[df_historico['hora_pura'] == ultima_hora_disponivel].copy()
            if df_filtrado.empty:
                return None, 0, 0
        
        def calcular_cor(row):
            if row['close'] > row['open']: return 'CALL'
            elif row['close'] < row['open']: return 'PUT'
            return 'DOJI'
            
        df_filtrado['cor'] = df_filtrado.apply(calcular_cor, axis=1)
        df_filtrado = df_filtrado[df_filtrado['cor'] != 'DOJI']
        
        total_velas = len(df_filtrado)
        if total_velas == 0:
            return None, 0, 0
            
        contagem = df_filtrado['cor'].value_counts()
        direcao_majoritaria = contagem.idxmax()
        velas_favoraveis = contagem.max()
        
        assertividade = (velas_favoraveis / total_velas) * 100
        return direcao_majoritaria, assertividade, total_velas

    def calcular_score_contexto(self, ativo, direcao_sinal, assertividade, df_contexto):
        """MÓDULO 2: Filtros de Contexto Avançados e Geração do Score (0 a 100)"""
        score = 0
        
        # PILAR A: Peso da Porcentagem Histórica (Máx: 40 pts)
        if assertividade >= 65.0: score += 40
        elif assertividade >= 55.0: score += 25
        else: score += 10 # Dá uma pontuação mínima se a direção se mantiver estável

        preco_atual = df_contexto.iloc[-1]['close']

        # PILAR B: Alinhamento com a Tendência Macro - EMA 21 (Máx: 30 pts)
        df_contexto['ema21'] = df_contexto['close'].ewm(span=21, adjust=False).mean()
        ema21_atual = df_contexto.iloc[-1]['ema21']
        
        if direcao_sinal == 'CALL' and preco_atual > ema21_atual: score += 30
        elif direcao_sinal == 'PUT' and preco_atual < ema21_atual: score += 30

        # PILAR C: Price Action - Suporte e Resistência 24H (Máx: 30 pts)
        df_24h = df_contexto.iloc[-24:]
        resistencia_24h = df_24h['high'].max()
        suporte_24h = df_24h['low'].min()
        zona_proximidade = preco_atual * 0.0003 
        
        if direcao_sinal == 'CALL':
            if preco_atual < (resistencia_24h - zona_proximidade): score += 30
        elif direcao_sinal == 'PUT':
            if preco_atual > (suporte_24h + zona_proximidade): score += 30

        return score

    def exportar_log_txt(self, ativo, horario, direcao, score, assertividade):
        """MÓDULO 3: Exportação do Arquivo Final de Sinais"""
        linha = f"ATIVO: {ativo} | HORÁRIO: {horario} | DIREÇÃO: {direcao} | SCORE: {score}/100 (Estatística Histórica: {assertividade:.1f}%) | GERADO EM: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}\n"
        try:
            with open(self.arquivo_saida, "a") as f:
                f.write(linha)
            print(f"[✓] Oportunidade em {ativo} salva em '{self.arquivo_saida}'!")
        except Exception as e:
            print(f"[-] Erro ao salvar arquivo de texto: {e}")

    def executar_catalogacao_horaria(self):
        """Orquestra a análise quantitativa em lote."""
        if not self.checar_conexao():
            return
            
        proxima_hora_dt = datetime.now() + timedelta(minutes=5)
        hora_alvo = proxima_hora_dt.hour
        horario_formatado = proxima_hora_dt.strftime("%H:00")
        
        print(f"\n==================================================")
        print(f"[*] INICIANDO CATALOGAÇÃO PARA A VELA DAS {horario_formatado}")
        print(f"==================================================")
        
        # Puxa 400 velas para garantir dados suficientes mesmo com gaps
        velas_para_puxar = 400 
        
        for ativo in self.paridades:
            df_historico = self.obter_candles(ativo, 60, velas_para_puxar)
            
            if df_historico is None or df_historico.empty:
                print(f"[-] Sem dados de resposta para {ativo}")
                continue
                
            direcao, assertividade, amostras = self.analisar_probabilidade_horaria(df_historico, hora_alvo)
            
            if not direcao:
                continue
                
            score_final = self.calcular_score_contexto(ativo, direcao, assertividade, df_historico)
            
            print(f"[>] {ativo}: Histórico: {assertividade:.1f}% ({direcao}) | Score Técnico: {score_final}/100")
            
            # Exporta sinais viáveis com margem técnica estável (Score >= 40)
            if score_final >= 40:
                self.exportar_log_txt(ativo, horario_formatado, direcao, score_final, assertividade)


# =====================================================================
# LOOP DE MONITORAMENTO EM SEGUNDO PLANO
# =====================================================================
if __name__ == "__main__":
    bot = RoboCatalogadorQuant(API_EMAIL, API_PASSWORD)
    
    if bot.conectar():
        print(f"\n[+] Catalogador Probabilístico robusto inicializado!")
        print("[+] Monitoramento ativo configurado de hora em hora.")
        
        # Executa o agendamento no minuto 55 de cada hora
        schedule.every().hour.at(":55").do(bot.executar_catalogacao_horaria)
        
        # Teste imediato forçado com tratamento de fuso
        bot.executar_catalogacao_horaria()
        
        while True:
            try:
                schedule.run_pending()
                time.sleep(1)
            except KeyboardInterrupt:
                print("\n[-] Catalogador finalizado pelo usuário.")
                break
            except Exception as e:
                print(f"[!] Erro no loop de execução: {e}")
                time.sleep(5)