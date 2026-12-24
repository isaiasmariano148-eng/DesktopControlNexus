-- Encrypted notes that let two computers find each other. Rows live at most about 10 minutes.
create table if not exists public.dcn_meeting (
  id bigint generated always as identity primary key,
  room text not null check (room ~ '^[0-9a-f]{32}$'),
  side text not null check (side in ('host', 'guest')),
  blob text not null check (length(blob) <= 24000),
  created_at timestamptz not null default now()
);
create index if not exists dcn_meeting_room on public.dcn_meeting (room, side, id);
create index if not exists dcn_meeting_age on public.dcn_meeting (created_at);
alter table public.dcn_meeting enable row level security;  -- no policy: only the edge function reaches it
revoke all on public.dcn_meeting from anon, authenticated;
