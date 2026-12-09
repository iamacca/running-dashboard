-- Running dashboard: schema Supabase (Postgres).
-- Esegui tutto questo file una volta in Supabase -> SQL Editor -> New query -> Run.
-- Poi esegui la riga in fondo con la TUA email per diventare l'unico utente autorizzato.

create extension if not exists "pgcrypto";

-- Chi può leggere/scrivere dal browser. Un solo proprietario.
create table if not exists app_owner (
  email text primary key
);

create or replace function is_owner() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from app_owner where email = (auth.jwt() ->> 'email'));
$$;

-- Parametri dell'atleta usati per zone e carico.
create table if not exists athlete_settings (
  id int primary key default 1 check (id = 1),
  hr_max int,                -- FC massima
  hr_rest int,               -- FC a riposo
  lthr int,                  -- FC di soglia (lattato)
  threshold_pace_s_per_km int, -- passo soglia in secondi/km
  utmb_index int,            -- UTMB Index generale
  itra_score int,            -- ITRA Performance Index
  capacities jsonb,          -- capacità attuali e gap per obiettivo (sync/goals.py)
  garmin_hr jsonb,           -- FC max, riposo, soglia, passo soglia letti da Garmin a ogni sync
  weekly_schedule jsonb,     -- settimana tipo: {"mon": {"acts": ["crossfit"], "note": ""}, ...}; acts: road, trail, crossfit, swim
  updated_at timestamptz default now()
);
insert into athlete_settings (id) values (1) on conflict do nothing;

-- Allenamenti sincronizzati da Garmin.
create table if not exists activities (
  id text primary key,                 -- id attività Garmin
  start_time timestamptz not null,
  name text,
  sport text,                          -- running, trail_running, treadmill_running...
  distance_m double precision,
  duration_s double precision,         -- tempo in movimento
  elapsed_s double precision,
  elevation_gain_m double precision,
  avg_hr double precision,
  max_hr double precision,
  avg_cadence double precision,
  avg_pace_s_per_km double precision,
  training_effect_aerobic double precision,
  training_effect_anaerobic double precision,
  vo2max double precision,
  -- Calcolati dallo script di analisi
  workout_type text,                   -- easy, long, tempo, intervals, race, recovery
  trimp double precision,              -- carico (TRIMP di Banister)
  hr_zone_s double precision[],        -- secondi in Z1..Z5
  decoupling_pct double precision,     -- deriva cardiaca seconda vs prima metà
  effectiveness_score int,             -- 0-100
  effectiveness_text text,             -- paragrafo in italiano
  goal_score int,                      -- valore per gli obiettivi 0-100 (sync/goals.py)
  goal_breakdown jsonb,                -- dettaglio per obiettivo A/B e paragrafo
  planned_workout_id uuid,
  laps jsonb,
  raw jsonb,
  synced_at timestamptz default now()
);
create index if not exists activities_start_idx on activities (start_time desc);

-- Gare a cui sei iscritto.
create table if not exists races (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  kind text not null default 'race' check (kind in ('race','time','capacity')),  -- gara o obiettivo personale
  race_date date,                      -- per gli obiettivi personali: "entro il", facoltativo
  distance_km double precision,
  capacity_key text,                   -- obiettivi di capacità: base, threshold, vo2, durability, climb
  target_value double precision,
  elevation_gain_m int,                -- dislivello positivo
  terrain text not null default 'road' check (terrain in ('road','trail')),
  location text,
  priority text not null default 'B' check (priority in ('A','B','C')),  -- A stagionale, B importante, C generico
  goal_time_s int,                     -- obiettivo in secondi
  result_time_s int,                   -- risultato a gara fatta
  notes text,
  url text,
  created_at timestamptz default now()
);

-- Piani mensili e singole sedute.
create table if not exists training_plans (
  id uuid primary key default gen_random_uuid(),
  month date not null unique,          -- primo giorno del mese
  summary text,                        -- obiettivo del mese e ragionamento
  created_at timestamptz default now()
);

create table if not exists planned_workouts (
  id uuid primary key default gen_random_uuid(),
  plan_id uuid references training_plans(id) on delete cascade,
  day date not null,
  workout_type text not null,          -- easy, long, tempo, intervals, recovery, rest, race
  title text not null,
  description text,                    -- struttura della seduta
  target_distance_km double precision,
  target_duration_min double precision,
  target_pace text,
  target_hr_zone text,
  completed_activity_id text references activities(id) on delete set null,
  original_day date,                   -- giorno scritto dal coach, se Andrea l'ha spostata
  moved_at timestamptz
);
create index if not exists planned_day_idx on planned_workouts (day);

-- Sicurezza: RLS attivo ovunque. Il browser accede solo se loggato come proprietario.
-- Lo script di sync usa la service_role key (solo nei GitHub Secrets) che bypassa RLS.
alter table app_owner enable row level security;
alter table athlete_settings enable row level security;
alter table activities enable row level security;
alter table races enable row level security;
alter table training_plans enable row level security;
alter table planned_workouts enable row level security;

drop policy if exists owner_read on activities;
create policy owner_read on activities for select using (is_owner());

drop policy if exists owner_all on races;
create policy owner_all on races for all using (is_owner()) with check (is_owner());

drop policy if exists owner_all on athlete_settings;
create policy owner_all on athlete_settings for all using (is_owner()) with check (is_owner());

drop policy if exists owner_read on training_plans;
create policy owner_read on training_plans for select using (is_owner());

drop policy if exists owner_read on planned_workouts;
create policy owner_read on planned_workouts for select using (is_owner());

-- Nessuna policy su app_owner: dal browser non si legge né si modifica.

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

-- Spostare le sedute dalla dashboard: funzione move_planned_workout,
-- vedi supabase/migrations/2026-12-08_move_workouts.sql (eseguilo dopo questo file).
-- Percorsi consigliati: tabella route_keys, vedi supabase/migrations/2026-12-08_route_keys.sql.

-- >>> Sostituisci con la tua email ed esegui:
-- insert into app_owner (email) values ('la-tua-email@esempio.it');
