# AliExpress: fluxo guiado por arquivos CSV

## Extensão 1.3.0

Escolha Mercado Livre ou AliExpress nos botões da extensão. Cada loja mantém sua
seleção e nome de captura no navegador e tem uma apresentação própria.
Não há mais botão "Abrir lote no sistema" em nenhuma loja.

- Mercado Livre: captura da página, seleção de até 30 produtos e cópia dos links.
- AliExpress: captura, seleção de até 150 produtos e um único CSV completo para o sistema.
  É possível acumular até 500 produtos localmente e selecionar os próximos 150.

## Fluxo do usuário

1. Capture os produtos no AliExpress e clique em **Baixar CSV de produtos**.
2. Abra **Gerenciar Ofertas → AliExpress** e importe o arquivo.
3. Confira nome, imagem e preço. Complete dados pendentes ou remova produtos.
   Clique em **Confirmar produtos e continuar** para salvar a revisão.
4. Baixe o CSV de links que o sistema prepara para o portal. O formato original
   foi preservado: uma coluna de URLs, cabeçalho opcional, aspas e linhas CRLF.
   Envie-o ao gerador Batch do portal AliExpress.
5. Importe o CSV de retorno ou cole seu conteúdo. O formato mostrado pelo usuário,
   `Original URL,Tracking ID,Tracking URL,Error Notes`, é aceito. A associação usa
   o ID da URL original e suporta linhas reordenadas. Produtos com erro ou ausentes
   são apresentados separadamente e não geram anúncios.
6. Confira os vínculos, marque a confirmação e gere os anúncios.
7. Selecione os canais e escolha **Adicionar à fila de automação** ou **Enviar agora**.
   A fila é a mesma utilizada pelas demais lojas e segue as configurações existentes.

As importações salvas aparecem em uma seção recolhida ao final da tela. A rota antiga
`/aliexpress/capturas` redireciona para a tela única, preservando o ID quando informado.

## Contrato do CSV da extensão

UTF-8 com BOM, vírgulas, campos entre aspas e cabeçalho:

```csv
product_url,title,image_url,price,currency
https://www.aliexpress.com/item/100000.html,Fone Bluetooth,https://ae01.alicdn.com/test.jpg,12.90,BRL
```

Os dados vêm exclusivamente do arquivo; não é necessário abrir ou salvar uma captura
antes da importação. Valores não capturados permanecem vazios para revisão. A moeda
é BRL e o preço usa ponto decimal, sem símbolo monetário. Fórmulas de planilha em
textos são neutralizadas na exportação. URLs e valores são validados na importação.

Arquivos antigos com uma única coluna de links são rejeitados com orientação para
exportar o CSV completo. Não é possível reconstruir imagem, título e preço apenas
com esses links, sem outra fonte de dados.

## Garantias e limites

A prévia de vínculos não grava dados nem cria ofertas. A confirmação revalida o CSV
contra a versão revisada da captura, rejeitando alterações feitas por outra aba.
Repetir a geração já concluída devolve a seleção existente. Gerar anúncios não cria
publicações; a escolha de encaminhamento é uma ação separada do usuário.

O retorno com apenas links de rastreamento ainda exige confirmação explícita da
ordem e correspondência com todos os produtos originais, inclusive os removidos.
Prefira o retorno com Original URL, que dispensa associação por posição.

A alteração do fluxo não comprova compatibilidade com todos os layouts atuais do
AliExpress. Dados que o coletor não reconhece continuam exigindo revisão. Nenhuma
consulta externa é feita para resolver o destino final ou validar titularidade dos
links de rastreamento.

## Atualização e verificação

- Recriar ZIP: `python extensions/package_extension.py`.
- Extrair o novo ZIP e recarregar a extensão em `chrome://extensions` ou `edge://extensions`.
- Atualizar frontend e backend juntos; esta mudança não adiciona migrações de banco.
- Backend: `python -m pytest tests/test_aliexpress_captures.py -q`.
- Frontend: `npm.cmd test` e `npm.cmd run build`.

Os testes usam dados sintéticos e SQLite, incluindo importação sem capturas prévias,
retorno reordenado, prévia sem efeitos, isolamento de conta, versão obsoleta e geração
idempotente. Bloqueios concorrentes do PostgreSQL não são simulados por SQLite.
