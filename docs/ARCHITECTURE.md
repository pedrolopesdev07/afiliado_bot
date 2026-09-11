# Arquitetura

O frontend Next.js usa App Router, TypeScript, Tailwind e TanStack Query. O cliente HTTP centralizado envia o cookie httpOnly e exibe estados vazios, carregamento e erro. O backend FastAPI mantém regras em serviços; SQLAlchemy async persiste UUIDs e snapshots monetários no PostgreSQL, com migrations Alembic.

O fluxo central é `Product → Offer → Publication`. Product descreve o item; Offer congela preço, desconto e copy comercial; Publication registra cada tentativa concreta de envio para um destino. Assim, um produto pode ter muitas ofertas e cada oferta muitas publicações.

`TelegramService` é a única fronteira com aiogram/Telegram Bot API. O token é criptografado por Fernet e descriptografado somente no momento da chamada. A publicação é criada e confirmada antes da chamada externa; depois uma transação curta grava `sent` ou `failed`.

O motor de copy detecta categoria por palavras-chave, considera campos realmente presentes e formata valores em pt-BR. `MarketplaceProvider` e `AffiliateProvider` isolam integrações externas. Mercado Livre usa capturas da extensão e links de afiliado inseridos pelo usuário; Shopee usa a Affiliate Open API GraphQL com assinatura SHA-256 do payload exato. Os resultados são normalizados antes da pontuação, revisão e fila, sem scraping de páginas privadas.
