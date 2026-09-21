# Assistente Gemini e WhatsApp

## Uso

Abra **Assistente IA** (`/intelligence`) para conversar sobre estratégia, fila e operação.
O backend coleta dados apenas da conta autenticada e inclui as últimas mensagens da conversa.
O histórico fica salvo no servidor e pode ser apagado. O assistente não executa publicações
nem altera limites. Em **Criar mensagem**, **Revisar** e **Publicação**, **Sugerir com IA**
apresenta três alternativas; aplicar uma delas preenche a edição para revisão/salvamento.
**Explicar com IA** consulta o diagnóstico real de um item da fila.

**Pesquisar atualidades** faz uma consulta com Google Search e apresenta fontes. Essa
etapa recebe somente a pergunta, sem o contexto operacional; em seguida, outra chamada
combina a pesquisa com os dados da conta. Perguntas não devem conter segredos.
As chamadas consomem a cota do projeto Gemini. Indisponibilidade/cota esgotada não altera
ofertas ou filas. Não há fallback silencioso para outro modelo.

Não existem dados de cliques, conversões ou receita no sistema. A análise usa publicações,
filas e histórico de números; não deve apresentar CTR ou lucro como observados.

## WhatsApp por Baileys

1. Em `/whatsapp`, adicione até quatro números pelo apelido.
2. Clique em Conectar e leia o QR em WhatsApp → Aparelhos conectados.
3. Sincronize grupos. O mesmo grupo pode estar associado a vários números participantes.
4. Configure horários de Brasília, intervalo e limites, e habilite o número.
5. Selecione uma oferta salva, revise o texto, selecione grupos e confira a distribuição.
6. Confirme para adicionar à fila. O worker processa a fila a cada minuto.

Os envios desta versão são de **texto com link**, sem envio de imagem separada. Não há
envio automático de teste ao conectar. O usuário deve escolher explicitamente os grupos.
A distribuição considera somente números conectados, habilitados e participantes do grupo,
exclui restrições registradas e compara capacidade restante/carga. A seleção é recalculada
na confirmação; horários e limites são reavaliados no envio. Não há redistribuição automática
de uma publicação já enfileirada para outro número após uma desconexão.

Os limites de hora e 24h contam tentativas, inclusive resultados incertos. Horários iguais
permitem o dia inteiro; janelas que atravessam meia-noite são aceitas. A deduplicação bloqueia
a mesma oferta no mesmo grupo por 30 dias, independentemente do número. Não deduplica produtos
que tenham sido cadastrados como ofertas diferentes.

A fila WhatsApp é independente das tabelas e limites do Telegram. Persistimos a tentativa
antes de enviar. Timeout/crash preserva `processing`; o serviço Baileys também mantém um
registro durável por tentativa, sem reenvio automático. Após cinco minutos, confira o grupo
e confirme recebimento ou ausência. Ausência vira falha; **Criar nova tentativa** exige ação
explícita e preserva o registro anterior. Não há promessa de entrega exatamente uma vez.

As métricas mostram tentativas, falhas, envios, tempo desde cadastro e eventos de conexão.
A carga percentual é uso dos limites configurados, **não probabilidade de banimento**.
Restrições são informadas pelo usuário; uma desconexão não é classificada como banimento.
Não é possível prever a vida útil de um número. Baileys usa WhatsApp Web e não é a API oficial.

## Configuração

Em `backend/.env` (ignorado pelo Git):

```dotenv
GEMINI_API_KEY=sua-chave
GEMINI_MODEL=gemini-3.8-flash
GEMINI_TIMEOUT_SECONDS=45
WHATSAPP_BRIDGE_URL=http://whatsapp:3100
WHATSAPP_BRIDGE_TOKEN=segredo-aleatorio-com-pelo-menos-32-caracteres
WHATSAPP_SESSION_ENCRYPTION_KEY=64-caracteres-hexadecimais
```

Gere os segredos com `secrets.token_urlsafe(32)` e `secrets.token_hex(32)`, respectivamente.
Não exponha o serviço Baileys à internet. O Compose não publica sua porta.
As sessões e os registros de tentativa são criptografados com AES-256-GCM e persistidos
no volume `whatsapp_sessions`. Preserve a chave ao reiniciar. Perder a chave exige novo
pareamento e perde acesso aos registros criptografados. Rode apenas uma instância do bridge
por volume; seu armazenamento local serializa escritas dentro de um processo.

```sh
docker compose build
docker compose run --rm backend alembic upgrade head
docker compose up -d
```

A migração `0018` cria as tabelas sem alterar as publicações Telegram existentes.
Para desenvolvimento sem Docker, execute `npm ci` e `node --env-file=../backend/.env server.mjs`
dentro de `whatsapp-bridge`, usando `WHATSAPP_BRIDGE_URL=http://localhost:3100` no backend.

## Validação

- Backend: `python -m pytest -q` e `python -m ruff check .`.
- Frontend: `npm test` e `npm run build`.
- Bridge: `npm ci` e `npm test`.
- Os testes usam Gemini/WhatsApp simulados, verificam isolamento, limites, idempotência,
  reserva persistida antes do envio, resultado incerto e criptografia de sessão.
- Pareamento e entrega em grupo real precisam de um número conectado pelo usuário.
- Testes SQLite não comprovam comportamento de locks concorrentes no PostgreSQL.

Referências: [Gemini](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash),
[Google Search](https://ai.google.dev/gemini-api/docs/generate-content/google-search),
[Baileys](https://github.com/WhiskeySockets/Baileys).
