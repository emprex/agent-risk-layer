-- Additive local Desk migration. No existing tickets are changed by this schema.
DO $migration$
DECLARE kind text;
BEGIN
  SELECT format_type(atttypid,atttypmod) INTO kind FROM pg_attribute
    WHERE attrelid='public.arl_workbench_tickets'::regclass AND attname='id' AND NOT attisdropped;
  IF kind IS NULL OR kind NOT IN ('uuid','text','character varying','character varying(36)') THEN
    RAISE EXCEPTION 'Unrecognised ticket identifier type';
  END IF;
  IF to_regclass('public.enkyron_ticket_files') IS NULL THEN
    EXECUTE format($ddl$
      CREATE TABLE public.enkyron_ticket_files (
        id uuid PRIMARY KEY,
        ticket_id %s NOT NULL REFERENCES public.arl_workbench_tickets(id) ON DELETE RESTRICT,
        filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 180),
        sha256 text NOT NULL CHECK (sha256=encode(pg_catalog.sha256(content),'hex')),
        content bytea NOT NULL CHECK (octet_length(content) BETWEEN 1 AND 10485760),
        added_by text NOT NULL DEFAULT current_user,
        added_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(ticket_id,sha256)
      )$ddl$,kind);
    REVOKE ALL ON public.enkyron_ticket_files FROM PUBLIC;
  END IF;
END $migration$;
