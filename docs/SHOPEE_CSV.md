# Importação Shopee para revisão

Em **Minerador Shopee → Importar links em massa da Shopee**, selecione o CSV
`BatchProductLinks` exportado pelo portal de afiliados e informe quando os links
foram gerados, no horário de Brasília. Clique em **Importar para revisão** e depois
em **Abrir fila de revisão**. Edite os produtos/anúncios, descarte os indesejados e
aprove os selecionados para a fila de automação com os destinos desejados.

- Formato: CSV, inclusive UTF-8 com BOM ou Windows-1252, delimitado por vírgula ou
  ponto e vírgula; até 5 MB e 1.000 produtos. Não aceita arquivos XLS/XLSX.
- Colunas: `Item Id`, `Item Name`, `Price`, `Sales`, `Nome da loja`,
  `Commission Rate`, `Commission`, `Product Link`, `Offer Link`.
- Preserva os links afiliados e a data informada. A validade operacional de sete
  dias continua contando da geração; importar ou aprovar não renova o link.
- Produtos existentes do mesmo usuário são ignorados, inclusive os rejeitados e
  aprovados; a reimportação não sobrescreve edições nem cria duplicatas.
- Linhas inválidas são reportadas; as demais entram na revisão. Arquivos com
  estrutura inválida ou acima dos limites são recusados por inteiro.
- Preços abreviados, como `1,6mil`, são convertidos para valores aproximados,
  destacados no resultado e indicados como aproximados nos anúncios. Confira o
  preço e edite a mensagem antes de aprovar.
- A importação consulta a API Shopee em lotes de dez produtos para obter foto,
  preço atual, avaliação, vendas, categoria e comissão. Confere o ID da loja e do
  produto antes de usar os dados. Preserva o link afiliado e a data do CSV.
- Se a API não retornar um produto, mantém os dados do CSV e exibe um aviso.
  Consultas têm limite de tempo; falhas e limites da Shopee não impedem a revisão.
- **Completar fotos e dados dos CSVs já importados** preenche campos vazios dos
  produtos pendentes. Não modifica preço, texto, links ou fotos já preenchidas.
  Produtos aprovados/rejeitados não são alterados. Na revisão ainda é possível
  adicionar uma foto manualmente ou publicar só texto.
- A mineração recorrente não altera nem aprova automaticamente produtos
  originados dessa importação. A criação da fila de envio exige aprovação.

API autenticada: `POST /api/v1/marketplaces/shopee/import-csv?generated_at=<ISO-8601>`.
Corpo: bytes do CSV; resposta: contagens, IDs criados, erros por linha e preços
aproximados e resultado das consultas à API. Não publica durante a importação.
