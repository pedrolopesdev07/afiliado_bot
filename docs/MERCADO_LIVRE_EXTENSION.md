# Extensão de captura Mercado Livre

Extensão Manifest V3 para Chrome e Edge **no computador**, integrada à página
`/mercado-livre/capturas`. Não exige OAuth do Mercado Livre.

## Atualização e instalação

1. Na pasta `backend`, execute `python -m alembic upgrade head` no banco configurado
   em `DATABASE_URL`, inclusive quando for Supabase. A nova migração `0013` cria
   `mercado_livre_captures`, com capturas por usuário e preços opcionais.
2. Atualize o backend e faça o build/deploy do frontend.
3. No painel, abra **Minerador Mercado Livre → Extensão e lotes capturados**.
4. Baixe e extraia o ZIP. Abra `chrome://extensions` ou `edge://extensions`, ative
   **Modo do desenvolvedor**, clique em **Carregar sem compactação** e escolha a
   pasta que contém `manifest.json`. Fixe a extensão na barra.
5. Configure na extensão o endereço inicial do painel, como `https://ofertas.exemplo.com`
   ou `http://localhost:3000`, sem caminhos. Não informe a URL da API.

Também é possível carregar diretamente `extensions/mercado-livre`.
Esta entrega não publica a extensão nas lojas dos navegadores.
Depois de alterar o código, execute `python extensions/package_extension.py` na raiz
para atualizar `frontend/public/extensions/ofertabot-mercado-livre.zip` antes do build.
Depois de instalar uma versão nova, recarregue a extensão na página de extensões.

## Operação

1. Abra uma busca, categoria ou página de produto do Mercado Livre Brasil.
2. Role para carregar os produtos e clique em **Capturar página atual**.
3. Selecione até 30 produtos. **Copiar links** copia imediatamente. **Abrir lote no
   sistema** abre a prévia no painel; clique em **Salvar lote** para persistir na conta.
4. Os lotes ficam em **Capturas salvas**. É possível salvar só os links e completar
   os preços depois, inclusive pelo celular no painel.
5. Confira títulos, preços e condições (Pix, cupons etc.), salve as alterações,
   marque a revisão e continue para os links afiliados. A composição é congelada.
6. No fluxo existente, copie as URLs para o gerador oficial e cole os links afiliados
   na mesma ordem. Processar cria mensagens para conferir/editar, sem publicar automaticamente.

Se a sessão expirar, abra o login em outra aba e tente salvar novamente.
A captura pendente fica em `sessionStorage` da aba; o popup mantém sua própria cópia
em `chrome.storage.local`. Fechar o popup não apaga a captura. Capturar outra página
substitui a captura local; capturar novamente a mesma página agrega links.

## Integridade e limites

- O coletor lê o DOM carregado. Não abre produtos, pagina automaticamente ou consulta
  a API. Captura até 500 links para selecionar 30. Mudanças no HTML podem exigir
  atualizar os seletores. Se a própria página não carregar, não há conteúdo para capturar.
- Produtos sem preço podem ser salvos, mas precisam ser completados antes de preparar
  ofertas. Preços riscados e percentuais não são importados automaticamente.
- IDs de catálogo são registrados como `catalog:MLB...`, sem serem tratados como IDs
  de anúncios. Quando o link inclui `wid`, o ID e esse parâmetro são preservados.
- O backend valida quantidade, URLs, valores e duplicatas. Capturas pertencem ao
  usuário autenticado. Salvamento é idempotente por usuário/chave; edição usa versão;
  preparação usa lock e retorna a mesma seleção quando repetida.
- Candidatos e links afiliados anteriores são preservados. A seleção recebe um
  snapshot dos dados revisados, identificado como `source=browser_extension` e
  `official_item=false`. A origem nunca é apresentada como confirmação pela API.
- O fragmento da URL transfere a captura ao painel, é validado e removido do endereço.
  O salvamento exige clique no painel. Não há token/senha na extensão nem necessidade
  de ampliar CORS; a extensão não acessa o Supabase diretamente.

## Testes

Na pasta `backend`: `python -m pytest tests/test_mercado_livre_captures.py -q`.
Usam SQLite em memória para validar persistência, idempotência, isolamento de usuário,
dados incompletos, revisão, snapshots e criação de ofertas sem fila. Não substituem
testes dos locks concorrentes no PostgreSQL.

Na raiz: `node extensions/tests/browser.mjs`. Testa o coletor e o popup em Chrome
headless com perfil temporário, sem usar a sessão real do usuário. Defina `CHROME_PATH`
se necessário. Os exemplos de DOM não garantem compatibilidade com todo HTML ao vivo.

Referências: [activeTab](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab)
e [chrome.scripting](https://developer.chrome.com/docs/extensions/reference/api/scripting).
