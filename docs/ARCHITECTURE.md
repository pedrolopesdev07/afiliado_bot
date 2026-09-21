# Arquitetura

## Assistente e WhatsApp

`LLMService` acessa Gemini por HTTPX e mantém a chave no backend. O contexto do assistente
é montado por uma lista explícita de campos da conta autenticada: diagnósticos, contagens,
histórico de conversa e dados operacionais WhatsApp. Não inclui credenciais. Pesquisa web
é uma chamada separada que recebe apenas a pergunta; a resposta com fontes é combinada
ao contexto em uma segunda chamada sem ferramentas de busca. O assistente não tem ferramentas
de escrita ou publicação. Sugestões são aplicadas pelo usuário aos editores existentes.

O serviço Node `whatsapp-bridge` mantém os sockets Baileys. A API interna exige um token
compartilhado e não tem porta publicada no Compose. Sessões e reservas de tentativa ficam
em arquivos criptografados com AES-256-GCM no volume `whatsapp_sessions`. A fila e o histórico
WhatsApp usam tabelas próprias, criadas pela migração `0018`. O worker bloqueia a conta antes
de avaliar limites e grava `processing` antes do envio. Resultado incerto exige conferência
manual. O bridge não faz retry de mensagens; reconexão do socket não repete publicações.

Veja [operação e limites](ASSISTENTE_WHATSAPP.md).

O frontend Next.js usa App Router, TypeScript, Tailwind e TanStack Query. O cliente HTTP centralizado envia o cookie httpOnly e exibe estados vazios, carregamento e erro. O backend FastAPI mantém regras em serviços; SQLAlchemy async persiste UUIDs e snapshots monetários no PostgreSQL, com migrations Alembic.

O fluxo central é `Product → Offer → Publication`. Product descreve o item; Offer congela preço, desconto e copy comercial; Publication registra cada tentativa concreta de envio para um destino. Assim, um produto pode ter muitas ofertas e cada oferta muitas publicações.

`TelegramService` é a única fronteira com aiogram/Telegram Bot API. O token é criptografado por Fernet e descriptografado somente no momento da chamada. A publicação é criada e confirmada antes da chamada externa; depois uma transação grava `sent` ou `failed`. Falhas de transporte com resultado incerto preservam `sending`.

O motor de copy detecta categoria por palavras-chave, considera campos realmente presentes e formata valores em pt-BR. `MarketplaceProvider` e `AffiliateProvider` isolam integrações externas. Mercado Livre usa capturas da extensão e links de afiliado inseridos pelo usuário; Shopee usa a Affiliate Open API GraphQL com assinatura SHA-256 do payload exato. Os resultados são normalizados antes da pontuação, revisão e fila, sem scraping de páginas privadas.

## Fila e confirmação de entrega

Celery Beat dispara o worker a cada minuto. No PostgreSQL, a seleção usa bloqueios de linha e um bloqueio transacional por bot para serializar a avaliação dos limites. O worker grava `processing` na fila e `sending` no histórico antes da chamada externa. Enquanto existir um item `processing`, outros itens do mesmo bot aguardam. A chamada tem prazo de 45 segundos; erros de rede, timeout e erros de servidor não autorizam retry automático.

Uma interrupção antes de gravar o resultado mantém a tentativa persistida. Após cinco minutos, o usuário confere o canal e confirma o recebimento ou a ausência da mensagem na central. A ausência confirmada marca o item como `failed`, sem reenviá-lo imediatamente. A confirmação usa bloqueio de linha para não alterar uma tentativa ainda sendo concluída pelo worker. Não há promessa de entrega exatamente uma vez: a confirmação manual precisa refletir o que ocorreu no canal.

## Importação de produtos

Links completos da Shopee com identificadores de produto consultam a API oficial antes do HTML. Links curtos podem usar os identificadores do destino mesmo se a página responder com bloqueio. No Mercado Livre social, os campos são extraídos dentro de um único `poly-card`; um card incompleto causa erro, sem aproveitar preço ou imagem de um vizinho.
