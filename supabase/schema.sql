-- AlfaChart accounts: one row per person, holding exactly the four things that should follow
-- them across devices. Everything else stays on the device.
-- Applied to project ytdrvbxdglhnnteqwkcc (org AlfaChart, free plan) on 2026-12-30.
create table if not exists public.user_state (
  user_id uuid primary key references auth.users(id) on delete cascade,
  portfolio jsonb not null default '[]'::jsonb,
  watchlist jsonb not null default '[]'::jsonb,
  signals   jsonb not null default '[]'::jsonb,
  settings  jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);

-- Row level security is the only thing standing between the browser and everyone else's data:
-- the publishable key ships in the bundle, so the policy does the work, not the key.
alter table public.user_state enable row level security;

drop policy if exists own_row_read on public.user_state;
drop policy if exists own_row_insert on public.user_state;
drop policy if exists own_row_update on public.user_state;

create policy own_row_read   on public.user_state for select using (auth.uid() = user_id);
create policy own_row_insert on public.user_state for insert with check (auth.uid() = user_id);
create policy own_row_update on public.user_state for update using (auth.uid() = user_id) with check (auth.uid() = user_id);

-- RLS policies alone are not enough: the browser talks to the table as the `authenticated` role,
-- and without these grants every read and write comes back "permission denied for table user_state"
-- (the SQL editor runs as postgres, so the table looks fine there). Applied 2026-12-30.
grant select, insert, update on public.user_state to authenticated;
