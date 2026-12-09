-- Parametri FC presi da Garmin (FC max, riposo, soglia, passo di soglia), aggiornati a ogni sync.
-- I valori inseriti a mano in Impostazioni restano un override.
-- Esegui una volta in Supabase -> SQL Editor -> New query -> Run. Si può rieseguire senza danni.
alter table athlete_settings add column if not exists garmin_hr jsonb;
notify pgrst, 'reload schema';
