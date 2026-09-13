# Links de afiliado em lote

Acesse **Links em lote** no menu (`/mercado-livre/links`). A extensão e seus lotes continuam disponíveis no botão da mesma tela.

1. Cole até 50 links já gerados pelo Mercado Livre, um por linha, e dê um nome ao lote.
2. Clique em **Gerar mensagens do lote**. Cada link usa o mesmo importador e gerador de texto de **Criar mensagem**. O link de afiliado colado é preservado na oferta.
3. Revise as fotos, preços e mensagens. Salve as edições antes de enviar.
4. Selecione as mensagens e até 10 destinos. **Publicar agora** envia as selecionadas em sequência; **Adicionar à fila** prepara os envios.
5. Para enviar automaticamente, configure intervalo mínimo e máximo, limite por hora e janela de horário de Brasília, e clique em **Salvar e iniciar automático**.

Os lotes ficam salvos no servidor. A geração de mensagens ocorre enquanto a tela está aberta; se interromper, reabra o lote e use **Retomar / tentar links pendentes**. Uma falha de leitura fica registrada no link sem descartar os demais. Para páginas que bloqueiem a leitura, use a extensão.

O automático tem controles próprios por lote e não depende de ativar a mineração da Shopee. O worker e o scheduler precisam estar em execução. A janela permite atravessar a meia-noite. O intervalo considera o último envio ao destino; o limite por hora é compartilhado pelo bot.

**Salvar e pausar** impede os próximos envios automáticos; uma publicação em andamento pode terminar. **Retirar da fila** cancela os envios pendentes da mensagem. Para retomar uma mensagem cancelada ou com falha, selecione-a e adicione novamente à fila. A mensagem não é reenviada para um destino já concluído. Produtos já publicados nos últimos 30 dias nesse destino são marcados como concluídos sem repetir o envio.

## Instalação da atualização

Atualize as dependências do backend e execute `alembic upgrade head` antes de iniciar backend e worker. A migração 0015 cria os lotes, seus links e a referência na fila. A dependência `tzdata` fornece os fusos horários também no Windows. Reinicie backend, worker, scheduler e frontend após a atualização.

## Envio sem confirmação

Se o worker for interrompido ou perder a resposta do Telegram, a tentativa permanece em andamento e bloqueia os próximos envios do mesmo bot. Abra a central de automação e confira o canal. Após cinco minutos desde o início da tentativa, os botões **Conferi: a mensagem chegou** e **Conferi: a mensagem não chegou** permitem resolver o estado. A primeira opção conclui o item; a segunda registra a falha e permite uma nova tentativa explícita. Adicionar o lote novamente não reenvia uma tentativa ainda sem confirmação.

## Verificação

`python -m pytest tests/test_link_imports.py -q` usa SQLite e simula tanto a leitura dos produtos como os envios ao Telegram. Cobre propriedade dos lotes, preservação dos links, falhas individuais, reentrada, edição, cancelamento, automático independente e ausência de reenvio. Os bloqueios concorrentes de PostgreSQL exigem validação específica nesse banco.
