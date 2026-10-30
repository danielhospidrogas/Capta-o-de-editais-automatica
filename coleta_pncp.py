import requests
import pandas as pd
import time
from datetime import date, timedelta

# ==========================================
# CONFIGURAÇÕES
# ==========================================

URL = "https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao"

hoje = date.today()
inicio = hoje - timedelta(days=1)

UF = "ES"

modalidades = {
    6: "Pregão Eletrônico",
    7: "Pregão Presencial",
    8: "Dispensa",
}

TAMANHO_PAGINA = 40

resultados = []

# ==========================================
# FUNÇÃO PARA CONSULTAR A API
# ==========================================

def consultar_pagina(params):
    max_tentativas = 5

    for tentativa in range(max_tentativas):
        espera = 15 * (tentativa + 1)

        try:
            resposta = requests.get(
                URL,
                params=params,
                timeout=60
            )
        except (requests.Timeout, requests.ConnectionError) as erro:
            print(f"Erro de rede: {erro}")
            print(f"Nova tentativa em {espera} segundos...")
            time.sleep(espera)
            continue

        print("URL consultada:", resposta.url)
        print("Status HTTP:", resposta.status_code)

        if resposta.status_code == 204:
            time.sleep(2)
            return {"data": [], "totalPaginas": 0}

        if resposta.status_code == 429:
            print(
                f"Limite de requisições atingido. "
                f"Aguardando {espera} segundos..."
            )
            time.sleep(espera)
            continue

        if resposta.status_code != 200:
            print("Mensagem de erro do PNCP:")
            print(resposta.text)
            resposta.raise_for_status()

        dados = resposta.json()

        time.sleep(2)

        return dados

    raise RuntimeError(
        f"Não foi possível concluir a consulta "
        f"após {max_tentativas} tentativas."
    )

# ==========================================
# COLETA DOS EDITAIS
# ==========================================

for codigo, nome_modalidade in modalidades.items():

    print("\n" + "=" * 50)
    print(f"Consultando: {nome_modalidade}")
    print("=" * 50)

    pagina = 1

    while True:

        params = {
            "dataInicial": inicio.strftime("%Y%m%d"),
            "dataFinal": hoje.strftime("%Y%m%d"),
            "codigoModalidadeContratacao": codigo,
            "uf": UF, 
            "pagina": pagina,
            "tamanhoPagina": TAMANHO_PAGINA,
        }

        dados = consultar_pagina(params)

        registros = dados.get("data", [])

        if not registros:
            print("Nenhum registro nesta página.")
            break

        total_paginas = dados.get("totalPaginas", 1)

        print(
            f"Página {pagina} de {total_paginas} "
            f"| Registros recebidos: {len(registros)}"
        )

        for item in registros:

            unidade = item.get("unidadeOrgao") or {}
            orgao = item.get("orgaoEntidade") or {}

            if unidade.get("ufSigla") != UF:
                continue

            resultados.append({
                "Controle PNCP": item.get(
                    "numeroControlePNCP"
                ),
                "Órgão": orgao.get("razaoSocial"),
                "Município": unidade.get("municipioNome"),
                "UF": unidade.get("ufSigla"),
                "Modalidade": nome_modalidade,
                "Número da compra": item.get("numeroCompra"),
                "Processo": item.get("processo"),
                "Objeto": item.get("objetoCompra"),
                "Publicação": item.get("dataPublicacaoPncp"),
                "Abertura": item.get("dataAberturaProposta"),
                "Encerramento": item.get(
                    "dataEncerramentoProposta"
                ),
                "Valor estimado": item.get(
                    "valorTotalEstimado"
                ),
                "Situação": item.get("situacaoCompraNome"),
                "Link de origem": item.get("linkSistemaOrigem"),
            })

        if pagina >= total_paginas:
            break

        pagina += 1

# ==========================================
# TRATAMENTO DOS RESULTADOS
# ==========================================

print("\nFinalizando a coleta...")

df = pd.DataFrame(resultados)

if not df.empty:

    if "Controle PNCP" in df.columns:
        df = df.drop_duplicates(
            subset=["Controle PNCP"]
        )

    if "Publicação" in df.columns:
        df = df.sort_values(
            by="Publicação",
            ascending=False,
            na_position="last"
        )

    nome_arquivo = f"editais_es_dia_{hoje}.xlsx"

    df.to_excel(
        nome_arquivo,
        index=False
    )

    print("\n" + "=" * 50)
    print("COLETA CONCLUÍDA!")
    print("=" * 50)
    print(f"Total de editais únicos encontrados: {len(df)}")
    print(f"Arquivo gerado: {nome_arquivo}")

else:
    print(
        f"Nenhum edital de {UF} foi encontrado "
        "no período consultado."
    )