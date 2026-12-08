-- Gare trail/strada con dislivello e punteggi UTMB/ITRA.
-- Esegui una volta in Supabase -> SQL Editor -> New query -> Run. Si può rieseguire senza danni.
alter table races add column if not exists terrain text not null default 'road';
alter table races drop constraint if exists races_terrain_check;
alter table races add constraint races_terrain_check check (terrain in ('road', 'trail'));
alter table races add column if not exists elevation_gain_m int;

alter table athlete_settings add column if not exists utmb_index int;
alter table athlete_settings add column if not exists itra_score int;

-- Fa rileggere subito le nuove colonne alla Data API
notify pgrst, 'reload schema';
