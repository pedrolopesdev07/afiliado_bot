# AliExpress: extensão e CSV de afiliados

A extensão OfertaBot 1.1.0 atende Mercado Livre (30 produtos) e AliExpress
(150 produtos por lote). O ZIP continua no endereço já utilizado pelo sistema:
`frontend/public/extensions/ofertabot-mercado-livre.zip`.

## Atualização

1. Atualize o backend e aplique `alembic upgrade head` na pasta `backend`.
   A migração 0017 cria `aliexpress_captures`; o comando de inicialização do
   backend no Docker Compose já aplica as migrações.
2. Atualize o frontend. AliExpress aparece em **Gerenciar Ofertas**.
3. Extraia novamente o ZIP e recarregue a extensão em `chrome://extensions`
   ou `edge://extensions`. Para regenerar o ZIP: `python extensions/package_extension.py`.

## Uso

1. Abra uma busca ou anúncio do AliExpress, role para carregar os anúncios e
   clique em **Capturar página atual**. A extensão lê somente a página aberta
   após o clique, sem navegar por produtos ou resolver desafios de acesso.
2. Selecione até 150 produtos. Capturas do AliExpress acumulam até 500 anúncios
   no navegador, eliminando duplicatas pelo ID do produto. Os rascunhos do
   AliExpress e Mercado Livre ficam separados.
3. Use **Exportar CSV AliExpress**. O arquivo contém uma coluna com URLs,
   UTF-8, linhas CRLF e campos entre aspas. Por padrão não há cabeçalho; se o
   modelo do portal tiver um, informe o nome no campo correspondente.
4. No portal de afiliados AliExpress, use **Gerar Links (Batch)**, selecione
   rastreamento e país, envie o CSV e gere o retorno. A extensão não gera nem
   substitui links de afiliado por conta própria.
5. Na extensão, use **Abrir lote no sistema**, salve a captura e confira título,
   preço e condições. É possível salvar e exportar somente links, mas preparar
   ofertas exige preencher os preços. Apenas preços explicitamente em reais
   reconhecidos na página são sugeridos; outras moedas ficam sem preço.
6. Clique em **Continuar para os links de afiliados** e importe o CSV retornado.
   Com URL original e link de rastreamento, o sistema associa pelo ID do produto,
   mesmo com linhas em outra ordem. CSVs separados por vírgula, ponto e vírgula
   ou tabulação, com cabeçalho e BOM opcionais, são aceitos.
7. Se o retorno tiver apenas uma coluna de links de rastreamento, confira a ordem
   e marque a confirmação correspondente. Nesse modo a associação é posicional,
   como no Mercado Livre. Linhas ausentes, falhas e duplicatas são rejeitadas.
8. Processe os links para preparar as ofertas e mensagens. Publicar ou agendar
   continua sendo uma ação separada no sistema.
9. Para outro arquivo, volte à extensão e use **Próximos 150**. Exporte e salve
   cada seleção como um lote independente antes de avançar.

O retorno reconhece links `https://s.click.aliexpress.com/e/...` e anúncios
`/item/ID.html` ou `/i/ID.html`. Não há consulta externa para resolver o destino
dos links de rastreamento. A validação evita trocas acidentais de linhas, mas
não comprova a titularidade da afiliação nem o destino final do rastreamento.

## Compatibilidade e testes

A captura foi verificada com fixtures de página em Chromium. Os seletores podem
precisar de ajustes quando o AliExpress alterar seu layout. O modelo CSV real
do portal não foi fornecido; o cabeçalho é configurável e a aceitação do arquivo
no portal deve ser conferida com o modelo disponível na conta.

`backend/tests/test_aliexpress_captures.py` verifica limites, validação,
associação de CSV fora de ordem, isolamento de conta/marketplace e o ciclo de
150 produtos sem duplicação de ofertas nem publicação automática. O ciclo de
banco usa SQLite; bloqueios concorrentes do PostgreSQL não são simulados.
`node extensions/tests/browser.mjs` verifica os coletores, limites, exportação,
rascunhos separados e transferência dos lotes.
