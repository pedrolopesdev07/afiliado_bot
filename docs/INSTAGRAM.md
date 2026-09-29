# Instagram: comentário → link por DM

Em **Instagram**, conecte sua conta profissional pública, selecione um post/Reel,
defina palavras ou frases e escolha uma oferta salva ou informe um link HTTPS.
A mensagem precisa conter `{link}`. **Conferir palavra e mensagem** é uma
simulação local: não envia DM. Salve a regra e ative quando estiver pronta.

## Configuração necessária na Meta e na hospedagem

1. Crie o aplicativo com **Instagram API with Instagram Login**. Configure uma
   política de privacidade pública adequada ao serviço e os demais dados pedidos
   no painel da Meta. Não é necessário vincular uma Página do Facebook.
2. Configure no `backend/.env` (não no frontend):

   ```dotenv
   INSTAGRAM_APP_ID=<Instagram App ID>
   INSTAGRAM_APP_SECRET=<Instagram App Secret>
   INSTAGRAM_PUBLIC_URL=https://api.seudominio.com
   INSTAGRAM_WEBHOOK_VERIFY_TOKEN=<segredo aleatorio escolhido por voce>
   INSTAGRAM_API_VERSION=v26.0
   ```

   Use os IDs/segredos da configuração **Instagram Login**, não os de outro
   produto. Não coloque tokens em logs, prints, commits ou chamados.
3. Publique a API com HTTPS válido. Configure `FRONTEND_URL` com a origem pública
   da interface e `NEXT_PUBLIC_API_URL` com a URL pública da API terminando em
   `/api/v1`. Para o cookie de sessão e o cookie temporário de OAuth, prefira
   interface e API no mesmo site (mesmo domínio ou subdomínios do mesmo domínio).
   O domínio usado pelo navegador ao iniciar a conexão precisa ser o domínio do
   callback. Cookies de localhost não são enviados ao callback público.
4. Configure `APP_ENV=production`, `JWT_SECRET` forte e
   `TELEGRAM_TOKEN_ENCRYPTION_KEY` válido (chave Fernet usada pelo cofre de tokens
   existente). Faça login no OfertaBot. **Não exponha a API administrativa em
   modo development**: o modo de desenvolvimento do projeto permite acesso local
   sem login. Se usar um túnel, exponha somente os callbacks públicos ou configure
   o ambiente de produção com autenticação.
5. Cadastre no painel Meta as URLs exibidas na tela **Instagram**:
   - OAuth: `/api/v1/instagram/oauth/callback`
   - Webhook: `/api/v1/instagram/webhook`
   - Desautorização: `/api/v1/instagram/deauthorize`
   - Exclusão de dados: `/api/v1/instagram/data-deletion`
6. Configure o campo de webhook **comments**, usando o mesmo verify token do
   backend. A verificação GET devolve `hub.challenge`; notificações POST exigem
   HMAC-SHA256 válido no cabeçalho `X-Hub-Signature-256`.
7. Solicite `instagram_business_basic` e
   `instagram_business_manage_comments`. O guia de webhooks fornecido exige
   Advanced Access para `comments`, aplicativo Live e conta pública. Concluir o
   login ou receber um webhook de teste não comprova liberação para produção.
   Siga App Review e demais exigências apresentadas no painel da sua conta Meta.
8. Reconstrua e recrie backend, frontend, worker e scheduler depois de configurar
   o ambiente. A migração `0021` cria as tabelas. Worker e scheduler precisam estar
   ativos para enviar mensagens e renovar tokens.
9. Use **Conectar / reconectar Instagram**, conceda as permissões e escolha a conta.
   O backend troca o código por token de longa duração, armazena criptografado e
   inscreve a conta em `comments`. Tokens elegíveis são renovados antes de expirar;
   tokens expirados ou permissões revogadas exigem reconexão.

## Comportamento

- Somente posts/Reels orgânicos da conta conectada. Lives, anúncios, Stories,
  respostas públicas e sequências de atendimento não fazem parte desta versão.
- Palavras inteiras ou comentário exato; ignora acentos, maiúsculas e espaços
  repetidos. Várias palavras/frases são separadas por vírgula na interface.
- Quando mais de uma regra corresponde ao mesmo comentário, vence a regra mais
  antiga. A chave única `(conta, comentário)` impede duas respostas.
- Só armazena comentários que correspondam a uma regra ativa. Não importa o
  histórico de comentários anteriores à assinatura do webhook.
- Confere o comentário na API antes de enviar, incluindo mídia, texto e data real
  de criação. O horário de recebimento do webhook não renova a janela de sete dias.
- A DM contém o link já na primeira mensagem. Não envia seguimentos: continuar
  a conversa exige resposta do destinatário e o respeito à janela aplicável.
- Ofertas salvas usam o link atual da oferta; links manuais usam o marketplace e
  a data de geração informados. Links expirados bloqueiam o envio; editar uma
  regra não renova a data de geração. A mensagem final tem até 1.000 caracteres.
- Pausar/desconectar cancela itens ainda pendentes. Uma requisição já enviada à
  Meta não pode ser desfeita. Remover regra preserva seu histórico.
- Webhooks são persistidos antes do ACK. O worker consulta a fila a cada 15 segundos;
  isso não garante latência de entrega, pois também depende da Meta e do worker.
- Recusas explícitas por limite podem voltar à fila com espera, no máximo cinco
  tentativas. Timeouts/erros de servidor em envios ou worker interrompido resultam
  em **envio não confirmado**, sem repetição automática.
- **Envio confirmado pela Meta** significa que a API retornou ID da mensagem;
  não comprova entrega ou leitura. Não seguidores podem receber em Solicitações.
- Desconectar apaga o token local, pausa regras e preserva o histórico. A revogação
  ou solicitação de exclusão assinada pela Meta remove conta, regras e respostas.
  Para retirar o acesso na Meta, remova também o aplicativo nas configurações da conta.

## Validação antes de ativar

Conecte a conta, confirme a inscrição do webhook, crie uma regra para um post de
teste e simule a palavra. Depois, com autorização de quem participa do teste,
comente pela outra conta e confira DM e histórico. Reenvie o mesmo webhook para
confirmar que não há segunda DM. Não use um envio de teste para prometer entrega
de todos os próximos. Credenciais reais e autorização da Meta não fazem parte do
código nem dos testes automatizados.

Referências fornecidas na conversa: Business Login for Instagram, Access Token,
Set up Instagram Webhooks, Comments e Send a Private Reply to a Commenter.
