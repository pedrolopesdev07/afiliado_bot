-- OfertaBot - schema inicial para Supabase/PostgreSQL
-- Execute este arquivo no SQL Editor de um projeto Supabase vazio.

create extension if not exists pgcrypto;

do $$ begin
  create type offerstatus as enum ('draft', 'ready', 'scheduled', 'published', 'expired', 'rejected');
exception when duplicate_object then null; end $$;

do $$ begin
  create type publicationstatus as enum ('pending', 'scheduled', 'sending', 'sent', 'failed', 'cancelled');
exception when duplicate_object then null; end $$;

do $$ begin
  create type destinationtype as enum ('channel', 'group', 'supergroup');
exception when duplicate_object then null; end $$;

do $$ begin
  create type templatetype as enum ('headline', 'funny', 'urgency', 'cta', 'body');
exception when duplicate_object then null; end $$;

do $$ begin
  create type copystyle as enum ('serious', 'casual', 'funny', 'aggressive', 'minimalist');
exception when duplicate_object then null; end $$;

create table if not exists public.users (
  id uuid primary key default gen_random_uuid(),
  email varchar(320) not null unique,
  password_hash varchar(255) not null,
  is_active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.telegram_bots (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id),
  name varchar(100) not null,
  telegram_id varchar(40) not null unique,
  username varchar(100),
  token_encrypted text not null,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.telegram_destinations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id),
  bot_id uuid not null references public.telegram_bots(id),
  name varchar(150) not null,
  chat_id varchar(100) not null,
  username varchar(100),
  destination_type destinationtype not null,
  active boolean not null default true,
  bot_can_post boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint uq_telegram_destination unique (bot_id, chat_id)
);

create table if not exists public.products (
  id uuid primary key default gen_random_uuid(),
  marketplace varchar(50) not null,
  external_id varchar(150) not null,
  title varchar(500) not null,
  description text,
  category varchar(100),
  image_url text not null,
  product_url text not null,
  price numeric(12,2) not null check (price > 0),
  original_price numeric(12,2),
  discount_percentage integer check (discount_percentage between 0 and 100),
  installments integer check (installments is null or installments > 0),
  installment_value numeric(12,2),
  available boolean not null default true,
  metadata jsonb not null default '{}'::jsonb,
  last_checked_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint uq_product_marketplace_external unique (marketplace, external_id)
);

create table if not exists public.offers (
  id uuid primary key default gen_random_uuid(),
  product_id uuid not null references public.products(id),
  affiliate_url text,
  price_snapshot numeric(12,2) not null,
  original_price_snapshot numeric(12,2),
  discount_snapshot integer,
  coupon varchar(100),
  generated_text text not null default '',
  edited_text text,
  status offerstatus not null default 'draft',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.publications (
  id uuid primary key default gen_random_uuid(),
  offer_id uuid not null references public.offers(id),
  bot_id uuid not null references public.telegram_bots(id),
  destination_id uuid not null references public.telegram_destinations(id),
  text text not null,
  image_url text,
  telegram_message_id varchar(100),
  status publicationstatus not null default 'pending',
  error_message text,
  scheduled_for timestamptz,
  sent_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.message_templates (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references public.users(id),
  name varchar(150) not null,
  template_type templatetype not null,
  category varchar(100),
  content text not null,
  style copystyle not null default 'funny',
  active boolean not null default true,
  weight integer not null default 1,
  use_count integer not null default 0,
  last_used_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists ix_users_email on public.users(email);
create index if not exists ix_telegram_bots_user_id on public.telegram_bots(user_id);
create index if not exists ix_telegram_destinations_user_id on public.telegram_destinations(user_id);
create index if not exists ix_offers_product_id on public.offers(product_id);
create index if not exists ix_publications_offer_id on public.publications(offer_id);
create index if not exists ix_publications_created_at on public.publications(created_at desc);

create or replace function public.set_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

do $$
declare
  table_name text;
begin
  foreach table_name in array array[
    'users', 'telegram_bots', 'telegram_destinations',
    'products', 'offers', 'publications', 'message_templates'
  ] loop
    execute format('drop trigger if exists set_updated_at on public.%I', table_name);
    execute format(
      'create trigger set_updated_at before update on public.%I for each row execute function public.set_updated_at()',
      table_name
    );
  end loop;
end $$;

-- O backend FastAPI acessa estas tabelas pela conexão PostgreSQL e aplica
-- suas próprias regras de autorização. Não exponha a service_role no frontend.
