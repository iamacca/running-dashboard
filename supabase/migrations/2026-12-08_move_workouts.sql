-- Spostare una seduta del piano di 1 o 2 giorni dalla dashboard.
-- Esegui una volta in Supabase -> SQL Editor -> New query -> Run. Si può rieseguire senza danni.

-- Giorno originale scritto dal coach (null = mai spostata).
alter table planned_workouts add column if not exists original_day date;
alter table planned_workouts add column if not exists moved_at timestamptz;

-- Il browser non scrive direttamente sulla tabella: passa da questa funzione, che controlla
-- che sia il proprietario, che la seduta non sia già fatta e che resti entro 2 giorni
-- dal giorno originale (si può anche riportarla al giorno originale).
create or replace function move_planned_workout(p_id uuid, p_day date)
returns planned_workouts
language plpgsql security definer set search_path = public as $$
declare
  w planned_workouts;
  orig date;
begin
  if not is_owner() then raise exception 'non autorizzato'; end if;
  select * into w from planned_workouts where id = p_id for update;
  if not found then raise exception 'seduta non trovata'; end if;
  if w.workout_type = 'rest' then raise exception 'i giorni di riposo non si spostano'; end if;
  if w.completed_activity_id is not null then raise exception 'seduta già fatta'; end if;
  orig := coalesce(w.original_day, w.day);
  if p_day < orig or p_day > orig + 2 then raise exception 'si può spostare solo di 1 o 2 giorni'; end if;
  if p_day < (now() at time zone 'Europe/Rome')::date then raise exception 'giorno già passato'; end if;
  update planned_workouts
     set day = p_day,
         original_day = case when p_day = orig then null else orig end,
         moved_at = case when p_day = orig then null else now() end
   where id = p_id
  returning * into w;
  return w;
end $$;

revoke all on function move_planned_workout(uuid, date) from public, anon;
grant execute on function move_planned_workout(uuid, date) to authenticated;

notify pgrst, 'reload schema';
