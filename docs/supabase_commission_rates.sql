-- Execute no SQL Editor do Supabase. Revise a data de vigência ao atualizar a tabela.
create extension if not exists pgcrypto;

create table if not exists public.commission_rates (
  id uuid primary key default gen_random_uuid(),
  marketplace varchar(50) not null default 'mercado_livre',
  affiliate_profile varchar(50) not null default 'generalist',
  category_name varchar(150) not null,
  direct_rate numeric(5,2) not null,
  indirect_rate numeric(5,2) not null,
  coupon_rate numeric(5,2) not null,
  effective_from timestamptz not null,
  effective_until timestamptz,
  source_url text,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (marketplace, affiliate_profile, category_name, effective_from)
);

alter table public.product_candidates add column if not exists marketplace_category_id varchar(100);
alter table public.product_candidates add column if not exists category_name varchar(150);
alter table public.product_candidates add column if not exists direct_commission_rate numeric(5,2);
alter table public.product_candidates add column if not exists indirect_commission_rate numeric(5,2);
alter table public.product_candidates add column if not exists coupon_commission_rate numeric(5,2);
alter table public.product_candidates add column if not exists estimated_direct_commission numeric(12,2);
alter table public.product_candidates add column if not exists estimated_indirect_commission numeric(12,2);
alter table public.product_candidates add column if not exists estimated_coupon_commission numeric(12,2);
alter table public.offers add column if not exists commission_category varchar(150);
alter table public.offers add column if not exists estimated_direct_commission numeric(12,2);
alter table public.offers add column if not exists estimated_indirect_commission numeric(12,2);
alter table public.offers add column if not exists estimated_coupon_commission numeric(12,2);

insert into public.commission_rates
  (marketplace, affiliate_profile, category_name, direct_rate, indirect_rate, coupon_rate, effective_from, source_url)
values
  ('mercado_livre','generalist','Beleza e Cuidado Pessoal',16,8,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Calçados, Roupas e Bolsas',16,8,5,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Esportes e Fitness',16,8,5,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Acessórios para Veículos',12,6,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Bebês',12,6,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Brinquedos e Hobbies',12,6,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Casa, Móveis e Decoração',12,6,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Construção',12,6,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Ferramentas',12,6,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Games',12,6,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Joias e Relógios',12,6,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Livros, Revistas e Comics',12,6,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Câmeras e Acessórios',5,2.5,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Celulares e Telefones',5,2.5,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Eletrodomésticos',5,2.5,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Eletrônicos, Áudio e Vídeo',5,2.5,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Informática',5,2.5,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Alimentos e Bebidas',0,0,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228'),
  ('mercado_livre','generalist','Mais Categorias',12,6,3,'2026-08-30','https://www.mercadolivre.com.br/ajuda/30228')
on conflict (marketplace, affiliate_profile, category_name, effective_from)
do update set direct_rate=excluded.direct_rate, indirect_rate=excluded.indirect_rate,
  coupon_rate=excluded.coupon_rate, source_url=excluded.source_url, active=true,
  updated_at=now();
