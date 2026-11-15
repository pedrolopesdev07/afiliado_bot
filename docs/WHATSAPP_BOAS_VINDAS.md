# Boas-vindas no WhatsApp

As boas-vindas ficam restritas aos destinos ativos marcados como selecionados
para ofertas no painel, com o numero habilitado e administrador do grupo.
Grupos apenas descobertos, sincronizados ou usados anteriormente nao autorizam
boas-vindas. A selecao e consultada no backend antes de cada envio; se a consulta
falhar, o bridge nao envia. As referencias dos grupos selecionados sao preparadas
na conexao e atualizadas a cada 30 segundos, sem saudar membros antigos.
A mensagem de boas-vindas e enviada antes do callback de oferta, para que uma
falha ou demora da fila nao atrase a saudacao.

Cada entrada confirmada também solicita uma oferta pendente da fila do mesmo
grupo. A oferta é enviada imediatamente, antecipando o agendamento e o intervalo
normal, com a conta habilitada e o destino ativo. A fila vazia não gera postagem.
Links vencidos e tentativas com resultado incerto continuam bloqueados.
O callback interno usa o token do bridge; eventos repetidos não repetem o envio.
O histórico usa a tabela de eventos existente, sem migração de banco.

O bridge envia uma mensagem curta com menção real a cada novo participante
somente nos grupos ativos selecionados para ofertas, de contas habilitadas. Funciona tanto para entrada por convite
quanto para adição, quando o WhatsApp entrega o evento `group-participants.update`
com ação `add`. O próprio bot e participantes administradores são ignorados.
O envio consulta os participantes atuais do grupo para confirmar a entrada e a função.
Entradas também são verificadas pelas notificações de sistema de adição, convite
aceito e entrada em grupos vinculados. Notificações duplicadas compartilham a mesma
proteção contra repetição.

A partir desta vers?o, cada conex?o registra os participantes existentes como
refer?ncia, sem saud?-los nem disparar ofertas por entradas anteriores.
As consultas peri?dicas apenas inicializam grupos ainda desconhecidos; diferen?as
entre listas n?o geram boas-vindas. Somente novas notifica??es de entrada s?o
processadas, e notifica??es de sistema com data anterior ? conex?o s?o ignoradas.
Sem uma refer?ncia v?lida, a primeira consulta apenas registra os membros atuais.
Ao reconectar, o sistema refaz a refer?ncia sem enviar mensagens retroativas.
A prote??o reconhece os identificadores de telefone e LID do mesmo participante.

Mensagem padrão:

> 🎉 Boas-vindas, @participante! Que bom ter você aqui! 😊 Aqui compartilhamos ofertas e cupons; é só clicar nos links para conferir. Aproveite e boas compras! 🛍️

O bot precisa ser administrador para enviar boas-vindas. Em grupos onde só
administradores podem escrever, a conta conectada precisa ser administradora.
Notificações repetidas são suprimidas por cinco minutos durante a conexão atual.
Se uma saída for recebida, uma nova entrada volta a gerar boas-vindas.
Falhas de envio são registradas sem nomes, números ou conteúdo e não são
reenviadas automaticamente para evitar duplicação em falhas de rede ambíguas.

## Histórico da conversa

A versão instalada do Baileys (6.7.22) não disponibiliza uma operação de envio
do histórico nativo para novos membros. Os tipos de mensagem do protocolo não
equivalem a uma implementação desse recurso. Por isso, o bridge não automatiza
o botão “Enviar histórico” e não encaminha mensagens antigas como substituto.
Esse compartilhamento continua manual no aplicativo WhatsApp.

## Ativação e validação

Recrie o serviço Compose `whatsapp` para carregar o código atualizado com
`docker compose up -d --build --no-deps whatsapp`. Não é
necessária migração nem alteração no banco. Verifique uma entrada de teste em
um grupo onde o bot possa escrever; eventos anteriores não geram boas-vindas
retroativas. Os testes locais usam sockets simulados e não enviam mensagens reais.

Execute os testes em `whatsapp-bridge` com `npm.cmd test`.
