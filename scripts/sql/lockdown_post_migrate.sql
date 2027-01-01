-- Post-migration lockdown for SupportFlow Staging/Production.
-- Run as servicedesk_migrator (or PostgreSQL admin) immediately after each `ServiceDesk.Migrator migrate`:
--   psql -v ON_ERROR_STOP=1 -U servicedesk_migrator -d servicedesk_staging -f scripts/sql/lockdown_post_migrate.sql

BEGIN;

DO $$
DECLARE
    v_fn record;
BEGIN
    REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
    REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC;

    -- A schema-wide REVOKE also touches extension-owned functions (for example,
    -- pgvector's vector_in). The migrator does not own those functions and
    -- therefore cannot change their ACLs. Lock down only functions it owns.
    FOR v_fn IN
        SELECT format(
            '%I.%I(%s)',
            n.nspname,
            p.proname,
            pg_get_function_identity_arguments(p.oid)
        ) AS function_signature
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public'
          AND p.proowner = (SELECT oid FROM pg_roles WHERE rolname = current_user)
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', v_fn.function_signature);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO servicedesk_app', v_fn.function_signature);
    END LOOP;

    REVOKE TRUNCATE, REFERENCES, TRIGGER ON ALL TABLES IN SCHEMA public FROM servicedesk_app;
    REVOKE UPDATE ON ALL SEQUENCES IN SCHEMA public FROM servicedesk_app;

    IF to_regclass('public."__EFMigrationsHistory"') IS NOT NULL THEN
        REVOKE ALL ON TABLE public."__EFMigrationsHistory" FROM PUBLIC, servicedesk_app;
    END IF;
END
$$;

COMMIT;
