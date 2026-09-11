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

Ofertas são cadastradas manualmente. Mercado Livre e Shopee têm contratos de provider, mas nenhuma integração falsa ou scraping frágil foi incluído. Agendamento, fila, busca automática, afiliados automáticos, recuperação de senha e multiusuário ficam para as fases seguintes. Em produção, sirva frontend/backend sob HTTPS para habilitar cookie `Secure`.

Veja [arquitetura](docs/ARCHITECTURE.md) e [roadmap](docs/ROADMAP.md).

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
