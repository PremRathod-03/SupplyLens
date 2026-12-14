\set ON_ERROR_STOP on
\getenv analytics_user ANALYTICS_DB_USER
\getenv analytics_password ANALYTICS_DB_PASSWORD
\getenv db_name POSTGRES_DB

-- This bootstrap is run by the local database owner after migration 008.
-- Passwords are read from the process environment, never command arguments.
SELECT format(
    'CREATE ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION CONNECTION LIMIT 3 PASSWORD %L',
    :'analytics_user', :'analytics_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=:'analytics_user')
\gexec
SELECT format(
    'ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION CONNECTION LIMIT 3 PASSWORD %L',
    :'analytics_user', :'analytics_password'
)
\gexec
SELECT format('ALTER ROLE %I SET search_path TO pg_catalog,analytics', :'analytics_user')
\gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO %I', :'db_name', :'analytics_user')
\gexec

-- Remove only the targeted PUBLIC DDL/TEMP rights, and clear direct analyst
-- grants on base objects. Other PUBLIC ACLs are left unchanged.
SELECT format('REVOKE CREATE,TEMP ON DATABASE %I FROM PUBLIC', :'db_name')
\gexec
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM :"analytics_user";
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM :"analytics_user";
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM :"analytics_user";
REVOKE ALL ON SCHEMA analytics FROM PUBLIC;
GRANT USAGE ON SCHEMA analytics TO :"analytics_user";
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA analytics FROM :"analytics_user";
GRANT SELECT ON analytics.v_inventory_position,analytics.v_supplier_performance,
    analytics.v_purchase_order_lines,analytics.v_shipment_status,
    analytics.v_procurement_expenditure,analytics.v_invoice_matching,
    analytics.v_approved_supplier_products,analytics.v_risk_projection_details
    TO :"analytics_user";

-- These operations are not needed for analytical reads and are executable by
-- PUBLIC by default in PostgreSQL; revoke their ambient grants for this DB.
REVOKE EXECUTE ON FUNCTION pg_catalog.pg_sleep(double precision) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION pg_catalog.pg_sleep_for(interval) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION pg_catalog.pg_sleep_until(timestamp with time zone) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION pg_catalog.pg_read_file(text) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION pg_catalog.pg_read_file(text,bigint,bigint,boolean) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION pg_catalog.pg_read_binary_file(text) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION pg_catalog.pg_read_binary_file(text,bigint,bigint,boolean) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION pg_catalog.pg_ls_dir(text) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION pg_catalog.pg_ls_dir(text,boolean,boolean) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION pg_catalog.pg_stat_file(text) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION pg_catalog.pg_stat_file(text,boolean) FROM PUBLIC;
