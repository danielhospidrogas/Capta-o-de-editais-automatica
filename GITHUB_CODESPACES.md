# Testar temporariamente pelo GitHub Codespaces

Esta pasta é uma cópia separada preparada para Codespaces. Os arquivos `Dockerfile`, `compose.yaml`, `iniciar.ps1` e `iniciar.sh` foram mantidos como estavam. A configuração adicional usa `compose.codespaces.yaml` e `.devcontainer/`.

## Antes de criar o Codespace

1. Crie um repositório **privado** no GitHub e envie o conteúdo desta pasta.
2. Confirme que o arquivo `.env` não foi enviado. Ele é ignorado pelo `.gitignore`.
3. No repositório, escolha **Code → Codespaces → Create codespace on main**.
4. Aguarde a inicialização dos serviços. O primeiro download do modelo de IA pode levar vários minutos e vários gigabytes de armazenamento.
5. Na aba **Ports**, mantenha a porta 8000 como **Private** e abra o endereço encaminhado pelo Codespaces. Não use `localhost:8000` no navegador local.
6. Entre com usuário `admin` e a senha inicial exibida durante a criação do Codespace. Troque a senha depois do primeiro acesso.

## Limites deste modo

- O Codespace executa a aplicação, o PostgreSQL e o Ollama em infraestrutura remota. O modelo Qwen 2.5 7B é baixado automaticamente para o volume do Ollama.
- A execução depende das cotas, políticas e cobrança do plano GitHub da conta/organização. Codespaces pode parar por inatividade e tem limite de duração contínua; consulte as regras atuais da conta antes de usar.
- A porta permanece privada por padrão para o criador do Codespace. Para permitir acesso de outras pessoas, a organização precisa suportar esse compartilhamento; não torne a porta pública para dados da empresa.
- Use somente dados fictícios ou de teste. Esta configuração é para demonstração temporária, não para produção ou dados reais da empresa.
- Ao excluir o Codespace, o banco e arquivos armazenados nos volumes dele podem ser perdidos. Faça backup antes de removê-lo.

## Segurança

O script `.devcontainer/bootstrap-codespaces.sh` gera senhas aleatórias para o PostgreSQL, a sessão e a conta inicial. O `.env` é criado no ambiente Codespaces e não deve ser commitado nem compartilhado. Não coloque tokens de API ou dados reais no repositório.
