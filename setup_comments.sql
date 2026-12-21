-- Kalidy Social: shared statuses and comments for the GitHub preview.
-- Paste into Supabase > SQL Editor > New query, then Run. Safe to run twice.
create table if not exists public.posts    (id text primary key, data jsonb not null, updated_at timestamptz default now());
create table if not exists public.comments (id text primary key, data jsonb not null, updated_at timestamptz default now());
alter table public.posts    enable row level security;
alter table public.comments enable row level security;
-- No login: anyone with the page can read, add and update. Nobody can delete.
drop policy if exists "read"   on public.posts;    create policy "read"   on public.posts    for select to anon using (true);
drop policy if exists "add"    on public.posts;    create policy "add"    on public.posts    for insert to anon with check (true);
drop policy if exists "change" on public.posts;    create policy "change" on public.posts    for update to anon using (true) with check (true);
drop policy if exists "read"   on public.comments; create policy "read"   on public.comments for select to anon using (true);
drop policy if exists "add"    on public.comments; create policy "add"    on public.comments for insert to anon with check (true);
drop policy if exists "change" on public.comments; create policy "change" on public.comments for update to anon using (true) with check (true);
grant select, insert, update on public.posts, public.comments to anon;
