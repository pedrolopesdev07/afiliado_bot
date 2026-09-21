# Roadmap

## Implementado

- Cadastro de produtos e ofertas, geração de texto, edição e revisão.
- Bots, múltiplos destinos e histórico de publicações.
- Capturas do Mercado Livre pela extensão e links de afiliado em lote.
- Scanner da Shopee pela Affiliate Open API, filtros e aprovação manual ou automática.
- Fila com Celery/Redis, agendamento, horários de Brasília, prioridades e limites.
- Diagnóstico da fila, bloqueio de repetição e conferência manual de envios sem confirmação.
- Assistente Gemini com histórico por conta, contexto operacional, sugestões revisáveis e diagnóstico de fila.
- Pesquisa de atualidades com Google Search, sujeita à cota do projeto Gemini.
- WhatsApp via Baileys: QR, até quatro números, grupos, distribuição e fila independente de texto com link.
- Indicadores observados de carga, envios, falhas e histórico de conexão dos números.

## Próximas etapas

- Métricas de cliques, conversão e receita de afiliados.
- Validação contínua das integrações com dados reais e mudanças dos marketplaces.
- Gestão multiusuário, recuperação de senha e assinaturas.
- Homologação de pareamento e entrega WhatsApp em grupos reais pelo usuário.
- Imagens separadas, afinidades de grupos e edição/reprogramação da fila WhatsApp.
