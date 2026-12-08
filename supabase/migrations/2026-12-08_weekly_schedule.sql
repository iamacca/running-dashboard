-- Settimana tipo (cosa fai ogni giorno). Esegui una volta in Supabase -> SQL Editor.
alter table athlete_settings add column if not exists weekly_schedule jsonb;
notify pgrst, 'reload schema';
