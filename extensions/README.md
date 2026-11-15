# Extensão OfertaBot 1.4.1

Compatível com Chrome e Edge. Mercado Livre e AliExpress mantêm seus fluxos anteriores.

## Instalação e atualização

1. Baixe o ZIP no sistema, em Shopee, AliExpress ou Mercado Livre → Lotes da extensão.
2. Extraia os arquivos para uma pasta permanente.
3. Em `chrome://extensions` ou `edge://extensions`, ative o modo do desenvolvedor e escolha **Carregar sem compactação**.
4. Se já estiver instalada, substitua os arquivos da pasta original e clique em **Recarregar** no cartão da extensão.

## Shopee

- Abra uma busca, categoria ou produto da Shopee Brasil. Selecione **Shopee** na extensão e capture a página. Apenas produtos carregados e visíveis são capturados, até 50 links únicos por página.
- **Copiar tudo** copia todos os links da fila local, sem removê-los. O portal da Shopee recebe no máximo 5 por colagem; esse botão serve para guardar ou usar a lista completa em outro lugar.
- **Copiar 5 links** copia os primeiros 5 selecionados (ou os restantes, quando houver menos de 5).
- Cole no portal da Shopee e volte à extensão. **Confirmar colagem** remove somente os links desse lote. Clique em **Copiar 5 links** novamente para copiar o próximo lote.
- **Cancelar cópia** preserva todos os links da fila. Não altera o conteúdo já copiado na área de transferência.
- O lote aguardando confirmação fica salvo ao fechar o popup. Durante a confirmação, a captura, seleção e limpeza ficam bloqueadas para preservar o lote.
- **Ignorar produtos já copiados nesta página** vem ativado e pode ser desativado. A escolha fica salva. Ao recapturar com o filtro ativo, links copiados por **Copiar tudo** ou **Copiar links**, e lotes de 5 com colagem confirmada, ficam de fora. Cancelar o lote não o marca como copiado.
- O histórico é separado por loja e endereço da página, persiste ao fechar o popup, limpar a fila ou visitar outra página. Para recapturar produtos anteriores, desative a opção e capture novamente. O filtro não se aplica à exportação CSV do AliExpress.

## Empacotamento e testes

Na raiz do projeto:

```powershell
python extensions/package_extension.py
node extensions/tests/browser.mjs
```

O ZIP gerado em `frontend/public/extensions/ofertabot-mercado-livre.zip` deve acompanhar as alterações de código da extensão. O nome do arquivo é mantido para preservar os links de download existentes. O build do frontend verifica a presença do pacote e dos arquivos necessários, falhando se estiver ausente ou incompleto.

Os testes usam páginas simuladas em um navegador Chromium isolado. A Shopee pode alterar seu HTML ou exigir login; capture novamente após rolar a página e carregar os produtos.
