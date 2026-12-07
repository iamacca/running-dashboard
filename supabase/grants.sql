-- Permessi per la Data API di Supabase.
-- I progetti Supabase recenti non danno più accesso automatico alle tabelle create via SQL:
-- senza queste righe sia lo script di sync sia la dashboard ricevono 403.
-- La sicurezza resta garantita da RLS: il ruolo "authenticated" vede solo i dati se is_owner().
grant usage on schema public to anon, authenticated, service_role;

grant all on all tables in schema public to service_role;
grant all on all sequences in schema public to service_role;

grant select on activities, training_plans, planned_workouts to authenticated;
grant select, insert, update, delete on races, athlete_settings to authenticated;
grant execute on function is_owner() to authenticated;
