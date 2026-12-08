-- Percorsi consigliati: chiave gratuita di openrouteservice salvata dalla dashboard.
-- Tabella a parte, leggibile e modificabile solo dal proprietario (RLS is_owner()).
-- Non è letta dagli script di sync né dal riepilogo per il coach.
-- Esegui una volta in Supabase -> SQL Editor -> New query -> Run. Si può rieseguire senza danni.
create table if not exists route_keys (
  id int primary key default 1 check (id = 1),
  ors_api_key text,
  updated_at timestamptz default now()
);
alter table route_keys enable row level security;
drop policy if exists owner_all on route_keys;
create policy owner_all on route_keys for all using (is_owner()) with check (is_owner());
grant select, insert, update on route_keys to authenticated;
grant all on route_keys to service_role;

notify pgrst, 'reload schema';
