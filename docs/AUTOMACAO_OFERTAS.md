# Automação de ofertas

O filtro Shopee resolve os IDs de categoria da API de afiliados mesmo quando o
cadastro antigo tem `external_id` vazio. O nome da categoria não é pesquisado no
título quando há um ID conhecido. Em erro 10000, a consulta tenta remover o
argumento opcional de lista; se necessário, confere a categoria pelos IDs dos
produtos em até 250 itens do catálogo e exibe um aviso de cobertura limitada.
Buscas por categoria em relevância começam na primeira página.

O menu **Gerenciar Ofertas** abre os mineradores. A entrada **Automação**, logo abaixo, concentra a revisão dos marketplaces, a fila de publicação e seus horários.

- **Shopee**: escolha revisão ou postagem direta antes de iniciar a busca. A mineração recorrente tem sua própria ativação e escolha de destino em `/shopee/configuracao`.
- Quando a busca Shopee não especifica um tipo de produto, a mineração alterna consultas de grupos diferentes (celulares/notebooks, consoles, casa/TV e fitness) e intercala os resultados. Tipo e categoria informados continuam limitando a busca; categorias sem ID não são reduzidas automaticamente ao subgrupo mais comum da primeira página.
- **Mercado Livre**: após gerar as mensagens e associar os links afiliados, escolha revisão ou postagem direta. É possível encaminhar o lote completo ou ofertas individuais.
- **Revisão**: edite título, preço, link afiliado e mensagem. Salve as edições antes de selecionar em lote. Adicione as ofertas aos grupos escolhidos na fila de publicação ou use **Postar agora**.
- **Publicação**: consulte os estados de envio, edite mensagens ainda não publicadas, ajuste prioridade, cancele itens ou retorne falhas à fila.
- **Configuração de envio**: controle ativação, intervalos, limite por hora e horários de Brasília. Salvar também aplica a configuração aos lotes antigos de links. Pausar a fila não desativa uma mineração recorrente configurada separadamente.

Encaminhar para revisão não envia mensagens. Adicionar à fila não força o envio: o worker usa a configuração ativa. **Postar agora** ignora os intervalos e horários, mantendo as verificações de destino e duplicidade. Confira falhas na fila e os envios nos logs.

## Controle de postagem

- Salve um bot e seus grupos como seleção padrão para novas aprovações. As publicações já enfileiradas mantêm seus destinos, que podem ser editados individualmente.
- Escolha preferência por Shopee, Mercado Livre ou nenhuma. A prioridade individual vem primeiro; dentro dela, o marketplace preferido vem antes da ordem de entrada.
- Na aba **Publicação**, escolha ordem de chegada, aleatória, menor/maior preço ou prioridade para itens masculinos/femininos. A prévia muda imediatamente e a escolha fica salva para os próximos envios do Telegram e WhatsApp. A ordem aleatória é estável enquanto os itens da fila não mudarem; a classificação de gênero usa título/categoria e pode não identificar todos os produtos.
- A prioridade manual e os horários agendados continuam prevalecendo sobre o filtro de ordem. A seleção de preço usa o preço salvo na oferta.
- Agende uma oferta ou a seleção em lote por data e horário, ou para a próxima ocorrência de um dia da semana. O agendamento é de um único envio, em Brasília, e respeita pausa, dias permitidos e limites de postagem. Não cria uma repetição semanal do mesmo produto.
- Controle limite por hora e por dia (por bot), intervalos entre envios ao mesmo grupo, dias da semana permitidos e bloqueio de repetição no grupo.
- Defina um prazo opcional de retirada por oferta ou um tempo máximo de permanência na fila. Esses controles são editoriais e não representam expiração da comissão. Ofertas fora do prazo são canceladas antes do envio automático.
- A fila mostra bot, grupo, data agendada e prazo. É possível filtrar por bot e por ofertas agendadas, alterar o destino, reprogramar, cancelar e tentar novamente. Tentar novamente preserva uma data futura; **Postar agora** antecipa o envio e ignora dias, horários e limites de ritmo, mas não o prazo explícito de retirada.

## Lembrete de comissão

O Mercado Livre informa uma janela de atribuição de 24 horas após o clique do comprador; a Shopee informa 7 dias após o clique. Isso não é uma expiração do link contada desde a captura ou postagem. As demais regras de elegibilidade e validação continuam aplicáveis.

Fontes: [Mercado Livre](https://www.mercadolivre.com.br/l/afiliados-janela-de-atribuicao) e [Shopee](https://help.shopee.com.br/portal/10/article/163055-Como-funcionam-as-atribui%C3%A7%C3%B5es%3A-vendas-diretas-ou-indiretas).

## Banco de dados

A migração `0016` adiciona as preferências de publicação, as datas de agendamento/retirada e um índice para os envios pendentes. A nova ordem da fila é guardada no JSON `publication_policy` já existente, sem coluna ou migração adicional. Execute `alembic upgrade head` antes de iniciar os serviços com o código atualizado. A rota antiga `/review` redireciona para `/automation`.


## Diagnóstico e revisão com salvamento automático

A central apresenta Revisar, Publicação e Ritmo. As publicações são agrupadas em programadas, aguardando, enviando, concluídas, com erro e canceladas. O endpoint de fila inclui `delay_reason` e `eligible_at`, calculados sem enviar mensagens ou testar bots no Telegram. O horário indica a liberação de uma restrição conhecida, não uma promessa de envio: outras regras e a concorrência podem adiar a publicação.

A revisão salva após um segundo de inatividade, mantém o rascunho quando a requisição falha e bloqueia aprovação em lote e troca de filtro enquanto há alterações pendentes. O botão Salvar edição permite tentar novamente. O checklist exige título com cinco caracteres, preço positivo, URL HTTP(S), mensagem com pelo menos 50 caracteres e destinos selecionados. O máximo de mensagem permanece 1024 caracteres.

Os perfis Agressivo, Equilibrado e Conservador preenchem o formulário; é necessário salvar para aplicar. A tela identifica o modo aplicado e a seleção pendente. Modos personalizados capturam os campos de ritmo e ficam persistidos na conta ao salvar a automação (até 20 modos). O horário do último salvamento é mostrado durante a sessão. Não há histórico persistente de alterações nem estimativa de comissão ou diagnóstico de bot offline sem dados comprovados.
