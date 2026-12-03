# OfertaBot

MVP de um painel para criar ofertas e publicá-las em canais e grupos do Telegram. É um monólito modular: Next.js no painel, FastAPI no backend e PostgreSQL. Tokens do Telegram são validados com `getMe`, criptografados em repouso e nunca retornados ao navegador.

## Executar com Docker

1. Copie `backend/.env.example` para `backend/.env` e `frontend/.env.example` para `frontend/.env`.
2. Gere uma chave Fernet: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` e configure `TELEGRAM_TOKEN_ENCRYPTION_KEY`.
3. Troque `JWT_SECRET`, `ADMIN_EMAIL` e `ADMIN_PASSWORD`.
4. Execute `docker compose up --build`.
5. Abra `http://localhost:3000`. A API e sua documentação ficam em `http://localhost:8000/docs`.

O container aplica `alembic upgrade head` e cria o administrador definido no ambiente de forma idempotente.

## Desenvolvimento local

Requer Python 3.12+, Node 22+ e PostgreSQL 16. No backend: `pip install -e ".[dev]"`, `alembic upgrade head`, `python -m app.seed`, `uvicorn app.main:app --reload`. No frontend: `npm install` e `npm run dev`.

Testes: `pytest` no backend, `npm run build` e `npm test` no frontend. Qualidade Python: `ruff check .`.

## Configurar o Telegram

Crie o bot conversando com `@BotFather`, copie o token e cadastre-o no painel. Adicione esse bot como administrador do canal ou grupo, com permissão de publicar. Em “Telegram”, informe o `@username` público ou o chat ID (normalmente negativo para canais privados). O painel valida acesso e permissão antes de habilitar o destino.

## Limitações atuais

O sistema já oferece cadastro manual, captura pela extensão do Mercado Livre, importação de links, revisão, múltiplos destinos e fila com agendamento, limites e horários. A Shopee possui scanner pela API oficial. A leitura de páginas públicas depende dos dados disponibilizados pelo marketplace e pode falhar; nesse caso, use a extensão ou o cadastro manual. Recuperação de senha, gestão multiusuário, assinaturas e métricas de conversão ficam para fases seguintes. Em produção, sirva frontend/backend sob HTTPS para habilitar cookie `Secure`.

Veja [arquitetura](docs/ARCHITECTURE.md) e [roadmap](docs/ROADMAP.md).

## WhatsApp e validade dos links

O menu **WhatsApp** permite conectar números, selecionar grupos e publicar ofertas.
Veja [configuração, uso e limites](docs/WHATSAPP.md).

A política de publicação bloqueia links após 24 horas no Mercado Livre e 7 dias na Shopee,
contadas da geração informada pelo usuário. São prazos operacionais configurados no painel,
não uma verificação da validade real no marketplace. Datas desconhecidas usam o cadastro
como estimativa, identificada na tela. Aprovar ou reagendar não renova a validade.
No dashboard, **Ofertas expiradas** abre a fila filtrada, onde é possível atualizar link,
data de geração e mensagem, ou cancelar o envio. A contagem considera ofertas distintas
pendentes/com falha, independentemente do período das métricas de envios.

## Mercado Livre pela extensão

Capture produtos com a extensão, revise os lotes e insira os links gerados no
portal de afiliados do Mercado Livre. Não é necessário configurar uma aplicação
ou conectar a conta ao painel. Veja o [guia da extensão](docs/MERCADO_LIVRE_EXTENSION.md).

Já tem os links de afiliado? Use **Links em lote** para gerar mensagens, revisar
e publicar imediatamente ou por uma fila automática. Veja o [guia de links em lote](docs/LINKS_EM_LOTE.md).

## Scanner oficial da Shopee

Configure `SHOPEE_APP_ID`, `SHOPEE_SECRET` e `SHOPEE_API_URL` no ambiente do
backend. A busca usa a Affiliate Open API GraphQL, prioriza comissão, desconto,
vendas e avaliação, e salva o `offerLink` com tracking. No modo manual os itens
ficam em revisão; no modo automático, regras com bot e destino promovem e
enfileiram as ofertas sem intervenção.

## Confiabilidade dos envios

A fila registra a tentativa antes de enviar ao Telegram. Timeout, perda de conexão ou interrupção do worker deixam o item em andamento, sem reenvio automático. Outros envios do mesmo bot aguardam a confirmação.

Após cinco minutos, a central de automação permite informar **Conferi: a mensagem chegou** ou **Conferi: a mensagem não chegou**. A segunda opção registra uma falha; use **Voltar à fila** ou **Postar agora** somente depois de conferir o canal.

## Validação local

Instale as dependências no mesmo ambiente usado pelos testes: `python -m pip install -e ".[dev]"` dentro de `backend`. `tzdata` já faz parte dessas dependências e fornece os horários de Brasília no Windows. Execute `python -m pytest -q` e `python -m ruff check .`. No frontend, execute `npm ci`, `npm test` e `npm run build`. No PowerShell com scripts desabilitados, use `npm.cmd`.

Os testes PostgreSQL exigem `TEST_DATABASE_URL` apontando para um banco exclusivo chamado `codex_miner_test`; eles recriam suas tabelas. Sem essa configuração, esses testes são ignorados. Os demais testes de publicação usam SQLite e Telegram simulado, sem enviar mensagens reais.

## Infraestrutura e acesso pelo celular

[Configuração do Docker, orquestração e implantação em nuvem](docs/infraestrutura.md).
