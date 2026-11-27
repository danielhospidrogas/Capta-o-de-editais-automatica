# Captação de Editais

Aplicação interna para localizar oportunidades públicas, filtrar editais pertinentes à empresa, revisar resultados e exportar os dados.

## Funcionalidades incluídas

- Painel web responsivo, operado pelo navegador na rede interna.
- PostgreSQL persistente em Docker; implantação equivalente em Windows ou Linux.
- Login individual, senhas armazenadas com Argon2, limitação de tentativas e perfis Administrador/Revisor.
- Administração de usuários, permissões, redefinição de senha e limite de PDFs por envio.
- Histórico de auditoria exclusivo do Administrador. O sistema não grava senhas no histórico.
- Coleta sob demanda e agendamento diário configurável em `America/Sao_Paulo`.
- Conectores oficiais do PNCP e dos módulos atual e legado da API de Dados Abertos do Compras.gov.br, consultando publicações de hoje e de ontem no ES. O formato do pregão no módulo legado fica para revisão quando a API não informa se é eletrônico ou presencial.
- Seleção de oportunidades com prazo de propostas ainda aberto ou data futura; editais sem prazo claro ficam para conferência.
- Classificação por IA local em classes de medicamentos, materiais médicos e hospitalares, materiais de consumo para saúde, suplementação, multicategoria e não identificada. Nutrição não faz parte do escopo de pertinência.
- PDFs de DIO-ES, AMUNES e Diário Oficial de Cariacica enviados manualmente, enfileirados e processados sequencialmente. PDFs pesquisáveis usam extração de texto; páginas digitalizadas usam OCR em português.
- Deduplicação por identificador PNCP, processo e impressão digital do registro; possíveis correspondências por texto ficam marcadas para revisão. Registros de Diário guardam nome do PDF e página como referência, sem depender de links.
- Prazos de retenção configuráveis pelo Administrador: 7 dias para PDFs e 4 meses para registros, como padrão inicial.
- Filtros por texto, fonte, modalidade, status e data de publicação; Excel exporta o conjunto filtrado.
- Relatórios Excel mensais arquivados por competência, com resumo, dados principais dos editais e pertinência indicada pelo revisor.
- Script de inicialização que gera segredos aleatórios na primeira instalação e script para backup do banco e dos PDFs e relatórios mensais.

## Requisitos do servidor

- Windows com Docker Desktop, ou Linux com Docker Engine e Docker Compose.
- Acesso à internet para as APIs oficiais.
- Ollama instalado no servidor com o modelo definido em `.env` para processar os PDFs e classificar oportunidades. A IA roda na infraestrutura da empresa; o sistema não envia esses documentos a um serviço externo por padrão.
- Espaço em disco para PostgreSQL, PDFs em fila e modelo de IA. O modelo local pode ocupar vários gigabytes.

## Instalação no Windows

1. Instale e inicie Docker Desktop.
2. Instale Ollama no servidor e baixe o modelo, por exemplo: `ollama pull qwen2.5:7b`.
3. Abra PowerShell na pasta do projeto e execute `.\iniciar.ps1`.
4. Na primeira execução, o script cria `.env` com senhas aleatórias e mostra a senha inicial de administrador uma única vez. Guarde-a e troque-a no painel depois do acesso.
5. Abra `http://localhost:8000`. Para uso por outros computadores, acesse o endereço interno do servidor e restrinja a porta 8000 à rede da empresa no firewall.

O contêiner web acessa o Ollama pelo endereço `host.docker.internal:11434`. Em Windows, se o Ollama estiver aceitando apenas conexões locais, configure o serviço Ollama para aceitar conexões do Docker e restrinja a porta 11434 pelo firewall da empresa.

## Instalação no Linux

1. Instale Docker Engine e o plugin Docker Compose.
2. Instale Ollama no servidor e baixe o modelo configurado.
3. Execute `bash iniciar.sh`; ele cria `.env` com segredos aleatórios e mostra a senha inicial do administrador uma vez.
4. Abra o endereço interno do servidor, troque a senha inicial e configure `OLLAMA_BASE_URL` para um endereço do Ollama acessível ao contêiner.
5. Restrinja o acesso de rede às portas do painel e da IA.

Para acesso pela rede corporativa, configure certificado HTTPS no proxy reverso adotado pela empresa e defina `SESSION_HTTPS_ONLY=true` em `.env`. A aplicação não deve ser exposta à internet pública sem uma camada HTTPS e controles de rede apropriados.

## Operação

- O administrador cria as contas e pode aumentar ou reduzir o limite diário de PDFs por usuário (3 por dia como padrão; de 1 a 100 configuráveis).
- Todos os usuários autenticados podem iniciar uma coleta manual ou ajustar o horário diário; cada alteração de horário fica auditada.
- Um worker único processa os PDFs em ordem, sem concorrência. PDFs com erro podem ser reenfileirados pelo usuário que os enviou ou pelo Administrador.
- A limpeza automática roda a cada quatro horas. Os registros de auditoria são mantidos fora do prazo de retenção dos editais.
- O painel mantém registros classificados como “Não pertinente” para rastreabilidade, mas os oculta por padrão; é possível exibi-los pelo filtro de status.
- `.\backup.ps1` no Windows (PowerShell 7) e `bash backup.sh` no Linux geram um pacote com o dump PostgreSQL e os arquivos persistentes, incluindo PDFs e relatórios mensais.

## Configuração da IA

Valores iniciais em `.env`: `AI_PROVIDER=ollama`, `OLLAMA_MODEL=qwen2.5:7b` e `OLLAMA_BASE_URL=http://host.docker.internal:11434`. O modelo e o endereço podem ser alterados conforme os recursos do servidor. Se o Ollama estiver indisponível, a coleta das APIs continua e os itens ficam pendentes de revisão; os PDFs com falha de análise mostram o erro e podem ser reenfileirados quando a IA voltar.

## Limites conhecidos

- O coletor consulta o módulo atual do Compras.gov.br para contratações PNCP e o módulo legado para licitações anteriores à Lei 14.133/2021. O formato legado pode não distinguir pregão eletrônico de presencial em todos os registros; esses casos ficam pendentes de revisão.
- A IA sugere extração e pertinência; o revisor continua responsável por validar casos incertos e tomar a decisão de participar.
- Antes do uso operacional, configure a rede/HTTPS, faça o primeiro backup e confira os endpoints com uma coleta real. A rede deste ambiente não permitiu iniciar Docker nem validar uma coleta live.
