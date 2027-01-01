-- Run as the Goose object owner with API clients still disconnected.
\set ON_ERROR_STOP on
BEGIN;
REVOKE ALL ON TABLE public.goose_db_version FROM PUBLIC, chit_api;
REVOKE ALL ON SEQUENCE public.goose_db_version_id_seq FROM PUBLIC, chit_api;
COMMIT;
