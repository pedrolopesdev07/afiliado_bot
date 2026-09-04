-- PostgreSQL. Script idempotente para criar e popular o catálogo de categorias da Shopee.
CREATE TABLE IF NOT EXISTS marketplace_categories (
    id uuid PRIMARY KEY,
    marketplace varchar(50) NOT NULL,
    external_id varchar(100),
    slug varchar(120) NOT NULL,
    name varchar(150) NOT NULL,
    active boolean NOT NULL DEFAULT true,
    sort_order integer NOT NULL DEFAULT 0,
    created_at timestamptz DEFAULT now(),
    updated_at timestamptz DEFAULT now(),
    CONSTRAINT uq_marketplace_categories_marketplace_slug UNIQUE (marketplace, slug)
);

CREATE INDEX IF NOT EXISTS ix_marketplace_categories_marketplace
    ON marketplace_categories (marketplace);

INSERT INTO marketplace_categories
    (id, marketplace, external_id, slug, name, active, sort_order)
SELECT md5('ofertabot:shopee:' || category.slug)::uuid,
       'shopee', NULL, category.slug, category.name, true, category.sort_order
FROM (VALUES
    ('acessorios-de-moda', 'Acessórios de Moda', 1),
    ('acessorios-para-veiculos', 'Acessórios para Veículos', 2),
    ('alimentos-e-bebidas', 'Alimentos e Bebidas', 3),
    ('animais-domesticos', 'Animais Domésticos', 4),
    ('automoveis', 'Automóveis', 5),
    ('beleza', 'Beleza', 6),
    ('bolsas-femininas', 'Bolsas Femininas', 7),
    ('bolsas-masculinas', 'Bolsas Masculinas', 8),
    ('brinquedos-e-hobbies', 'Brinquedos e Hobbies', 9),
    ('casa-e-construcao', 'Casa e Construção', 10),
    ('celulares-e-dispositivos', 'Celulares e Dispositivos', 11),
    ('computadores-e-acessorios', 'Computadores e Acessórios', 12),
    ('cameras-e-drones', 'Câmeras e Drones', 13),
    ('eletrodomesticos', 'Eletrodomésticos', 14),
    ('esportes-e-lazer', 'Esportes e Lazer', 15),
    ('jogos-e-consoles', 'Jogos e Consoles', 16),
    ('livros-e-revistas', 'Livros e Revistas', 17),
    ('moda-infantil', 'Moda Infantil', 18),
    ('motocicletas', 'Motocicletas', 19),
    ('mae-e-bebe', 'Mãe e Bebê', 20),
    ('papelaria', 'Papelaria', 21),
    ('relogios', 'Relógios', 22),
    ('roupas-femininas', 'Roupas Femininas', 23),
    ('roupas-masculinas', 'Roupas Masculinas', 24),
    ('roupas-plus-size', 'Roupas Plus Size', 25),
    ('sapatos-femininos', 'Sapatos Femininos', 26),
    ('sapatos-masculinos', 'Sapatos Masculinos', 27),
    ('saude', 'Saúde', 28),
    ('shopee-doacoes', 'Shopee Doações', 29),
    ('viagens-e-bagagens', 'Viagens e Bagagens', 30),
    ('audio', 'Áudio', 31)
) AS category(slug, name, sort_order)
ON CONFLICT (marketplace, slug) DO UPDATE SET
    name = EXCLUDED.name,
    active = EXCLUDED.active,
    sort_order = EXCLUDED.sort_order,
    updated_at = now();
