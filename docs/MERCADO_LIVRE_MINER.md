# Mercado Livre: capturas e lotes

O fluxo usa a [extensão de captura](MERCADO_LIVRE_EXTENSION.md), sem conexão de conta ou API do Mercado Livre.

1. Capture os produtos da página aberta com a extensão.
2. Abra `/mercado-livre/capturas`, revise os dados e salve o lote.
3. Prepare o lote e continue em `/mercado-livre`.
4. Copie os links dos produtos, gere os links de afiliado no Mercado Livre e cole-os no lote correspondente.
5. Processe os links, revise as mensagens e publique no destino escolhido.

As seleções e ofertas existentes continuam disponíveis. A mineração automática pela API permanece disponível apenas para a Shopee.

## Atualização

Execute `alembic upgrade head` no backend. A migração 0014 desativa regras antigas de mineração do Mercado Livre e remove a tabela de credenciais OAuth. Capturas, seleções, ofertas e histórico de buscas são preservados. O downgrade recria a tabela vazia; não recupera credenciais nem reativa regras.
