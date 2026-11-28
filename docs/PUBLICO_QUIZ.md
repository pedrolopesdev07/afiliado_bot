# Ofertas por público

`GET /api/v1/offers?publico=homem` retorna ofertas masculinas e unissex.
`GET /api/v1/offers?publico=mulher` retorna ofertas femininas e unissex.
`incluir_unissex=false` restringe ao público informado. A autenticação existente
continua obrigatória; credenciais devem permanecer no servidor do site.
Sem `publico`, o retorno existente é preservado. Valores inválidos retornam 422.

A classificação é calculada por título, categoria e descrição. Não usa cor para
inferir público e não analisa imagens. Produtos sem evidência são classificados
como não identificados e ficam fora dos filtros explícitos desta API.
Não cria tabelas nem altera produtos existentes.

No site `leadpaing`, o quiz aplica o filtro ao catálogo e aos destaques em
`src/quiz.js`: exclui produtos do público oposto e conserva produtos gerais sem
público identificado e unissex. Assim, eletrônicos continuam disponíveis para
ambos. Sem informar gênero, o catálogo permanece completo. A seleção não muda
ao ordenar por preço, desconto ou data, nem ao atualizar o feed.
