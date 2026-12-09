-- Score obiettivo: gare e obiettivi personali nella stessa tabella, con la stessa priorità.
--   A = stagionale (una sola attiva), B = importante (al massimo 3), C = generico.
-- Esegui una volta in Supabase -> SQL Editor -> New query -> Run. Si può rieseguire senza danni.

-- Tipo di obiettivo: gara in calendario, tempo su distanza (es. 5 km in 20'), capacità (es. lungo da 35 km).
alter table races add column if not exists kind text not null default 'race';
alter table races drop constraint if exists races_kind_check;
alter table races add constraint races_kind_check check (kind in ('race', 'time', 'capacity'));
-- Gli obiettivi personali possono non avere una data ("entro il" facoltativo) né una distanza.
alter table races alter column race_date drop not null;
alter table races alter column distance_km drop not null;
-- Obiettivi di capacità: quale capacità e valore da raggiungere.
--   base: passo (s/km) alla FC aerobica · threshold: passo (s/km) alla soglia · vo2: VO2max
--   durability: lungo in km-sforzo (km + D+/100) · climb: D+ a settimana (m)
alter table races add column if not exists capacity_key text;
alter table races add column if not exists target_value double precision;

-- Per ogni allenamento: score per gli obiettivi (0-100) e dettaglio per ogni obiettivo A e B.
alter table activities add column if not exists goal_score int;
alter table activities add column if not exists goal_breakdown jsonb;

-- Ultima fotografia delle capacità e dei gap, per la dashboard e per il coach.
alter table athlete_settings add column if not exists capacities jsonb;

notify pgrst, 'reload schema';
