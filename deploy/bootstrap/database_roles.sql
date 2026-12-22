-- One PostgreSQL role per service (A-03). Runs on every start as the operator, and only
-- changes what is not in place yet. Needs these psql variables: auth_role, auth_password,
-- auth_schema, operational_role, operational_password, operational_schema.
\set ON_ERROR_STOP on
\set QUIET on
\pset tuples_only on
-- Services can create objects in public: never resolve a name there with operator rights.
SET search_path = pg_catalog;
SET client_min_messages = warning;
-- A failed statement would otherwise be logged with its password.
SET log_min_error_statement = panic;
SET lock_timeout = '60s';

BEGIN;
SELECT pg_advisory_xact_lock(127001, 45) IS NULL AS ignored \gset

SELECT format('CREATE ROLE %I', r) FROM unnest(ARRAY[:'auth_role', :'operational_role']) r
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = r) \gexec
ALTER ROLE :"auth_role" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'auth_password';
ALTER ROLE :"operational_role" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'operational_password';

CREATE SCHEMA IF NOT EXISTS :"auth_schema";
CREATE SCHEMA IF NOT EXISTS :"operational_schema";
REVOKE ALL ON SCHEMA :"auth_schema" FROM PUBLIC, :"operational_role";
REVOKE ALL ON SCHEMA :"operational_schema" FROM PUBLIC, :"auth_role";
-- Operational creates one schema per tenant and keeps a few tables in public. Auth creates neither.
SELECT format('GRANT CREATE ON DATABASE %I TO %I', current_database(), :'operational_role') \gexec
GRANT USAGE, CREATE ON SCHEMA public TO :"operational_role";

-- Tenant schemas always start with tenant_ (sanitize_schema_name). In public only the
-- operator's own objects move, and any other schema is left alone.
CREATE TEMP TABLE kf_schemas ON COMMIT DROP AS
SELECT n.oid, n.nspname, n.nspowner, r.oid AS owner, r.rolname, n.nspname = 'public' AS shared
FROM pg_namespace n
JOIN pg_roles r ON r.rolname = CASE WHEN n.nspname = :'auth_schema' THEN :'auth_role' ELSE :'operational_role' END
WHERE n.nspname IN (:'auth_schema', :'operational_schema', 'public') OR starts_with(n.nspname, 'tenant_');

SELECT format('ALTER SCHEMA %I OWNER TO %I', nspname, rolname)
FROM pg_temp.kf_schemas WHERE NOT shared AND nspowner <> owner \gexec

-- A sequence owned by a column follows its table. Objects of an extension stay with it.
SELECT format('ALTER TABLE %I.%I OWNER TO %I', s.nspname, c.relname, s.rolname)
FROM pg_temp.kf_schemas s JOIN pg_class c ON c.relnamespace = s.oid
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f') AND c.relowner <> s.owner
  AND (NOT s.shared OR c.relowner = current_user::regrole)
  AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid
                  AND (d.deptype = 'e' OR (c.relkind = 'S' AND d.deptype IN ('a', 'i')
                                           AND d.refclassid = 'pg_class'::regclass)))
ORDER BY c.relkind = 'S' \gexec

SELECT format('ALTER ROUTINE %s OWNER TO %I', p.oid::regprocedure, s.rolname)
FROM pg_temp.kf_schemas s JOIN pg_proc p ON p.pronamespace = s.oid
WHERE p.proowner <> s.owner AND (NOT s.shared OR p.proowner = current_user::regrole)
  AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e') \gexec

SELECT format('ALTER TYPE %I.%I OWNER TO %I', s.nspname, t.typname, s.rolname)
FROM pg_temp.kf_schemas s JOIN pg_type t ON t.typnamespace = s.oid
WHERE t.typtype IN ('e', 'd') AND t.typowner <> s.owner AND (NOT s.shared OR t.typowner = current_user::regrole)
  AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid = 'pg_type'::regclass AND d.objid = t.oid AND d.deptype = 'e') \gexec
COMMIT;
