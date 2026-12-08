# Running dashboard

Dashboard personale per gli allenamenti di corsa: insights stile Garmin/Strava,
un paragrafo di efficacia per ogni allenamento, calendario gare e piano mensile.
Costo: zero (GitHub Pages + GitHub Actions + Supabase free).

## Come funziona

```
Garmin Personal API ──(GitHub Action ogni notte)──> analisi ──> Supabase (Postgres, RLS)
                                                                    ^
                         GitHub Pages (solo codice statico) ──login──┘
```

- `web/`: la dashboard (HTML + JS, nessun build). Login con link via email (Supabase Auth).
- `sync/`: script Python che scarica le corse da Garmin, calcola zone, carico (TRIMP),
  deriva cardiaca, tipo di seduta e scrive il paragrafo di efficacia.
- `supabase/schema.sql`: tabelle e regole di sicurezza.
- `sync/month_summary.py` e `sync/import_plan.py`: riepilogo del mese per il coach e import del piano.

## Sicurezza

- Nel repo c'è **solo codice**. Nessun dato, nessuna chiave segreta.
- La chiave `anon` in `web/config.js` è pubblica per design: senza login come proprietario
  le regole RLS non restituiscono nulla.
- La `service_role` key di Supabase e il token Garmin stanno **solo** nei GitHub Secrets
  e li usa solo la Action di sincronizzazione.
- Solo l'email inserita in `app_owner` può leggere i dati. In Supabase disattiva le nuove
  registrazioni (Authentication -> Sign In / Providers -> "Allow new users to sign up" off)
  dopo aver creato il tuo utente.

## Setup

1. **Supabase**: crea un progetto free (regione Frankfurt). In SQL Editor esegui
   `supabase/schema.sql`, poi `insert into app_owner (email) values ('tua@email');`.
   In Authentication -> Users crea il tuo utente con la stessa email.
   In Authentication -> URL Configuration aggiungi l'URL di GitHub Pages ai Redirect URLs.
2. **web/config.js**: inserisci Project URL e chiave anon.
3. **GitHub**, Settings -> Secrets and variables -> Actions:
   - Secrets: `SUPABASE_SERVICE_KEY`, `GARMIN_PERSONAL_API_KEY`
   - Variables: `SUPABASE_URL`
4. **Pages**: rendi il repo pubblico, poi Settings -> Pages -> Source: GitHub Actions.
5. **Storico**: Actions -> Sync Garmin -> Run workflow con `days = 365`.
   Vengono importati tutti gli sport: le corse hanno zone e paragrafo di efficacia,
   gli altri (CrossFit, nuoto...) contano nel carico e nei grafici.

## Aggiornare il database

Quando una modifica aggiunge colonne, trovi lo script in `supabase/migrations/`: eseguilo una
volta in Supabase -> SQL Editor. `schema.sql` resta la versione completa per un progetto nuovo.

## Piano mensile

Riepiloghi e piani sono dati personali, quindi **non stanno in questo repo pubblico** ma nel
repo privato `running-dashboard-coach`, che usa il codice di questo repo:

1. Il 1° del mese, alle 6:00 italiane, una Action del repo privato esegue `month_summary.py`
   e salva `inbox/YYYY-MM.json` (solo dati Garmin, nessun nome di attività né luogo).
2. Poco dopo un'attività programmata di Claude legge il riepilogo e le istruzioni del coach
   (`COACH.md` nel repo privato) e scrive `plans/YYYY-MM.json`.
3. Una Action del repo privato importa il piano su Supabase e compare nella scheda Piano.

Segreti del repo privato: `SUPABASE_SERVICE_KEY` (secret) e `SUPABASE_URL` (variable),
gli stessi di questo repo.

## Paragrafo di efficacia

Regole fisse e trasparenti (`sync/analysis.py`), partendo da 70/100:

| Controllo | Effetto |
|---|---|
| Distribuzione nelle zone coerente col tipo di seduta | ±15-20 |
| Deriva cardiaca (Pa:HR) su facili, lunghi e medi | +10 / -10 |
| Rispetto della distanza prevista dal piano | +5 / -5 |
| Forma molto negativa (sovraccarico) | -5 |

Le zone usano la FC di soglia se impostata, altrimenti la riserva cardiaca (Karvonen).
