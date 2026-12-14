"""Live PostgreSQL checks for the dedicated analytical principal."""

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.structured_retrieval.sql_policy import VIEW_COLUMNS


def verify_analytical_role(engine: Engine, expected_user: str = "supplylens_analyst") -> dict:
    """Verify effective grants as the configured analyst, without returning secrets."""
    with engine.connect() as connection:
        with connection.begin():
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            identity = connection.execute(text("""
                SELECT current_user AS current_user,current_setting('search_path') AS search_path,
                    current_setting('transaction_read_only') AS transaction_read_only,
                    r.rolsuper,r.rolcreatedb,r.rolcreaterole,r.rolreplication,r.rolinherit,
                    has_database_privilege(current_user,current_database(),'CONNECT') can_connect,
                    has_database_privilege(current_user,current_database(),'CREATE') can_create_in_database,
                    has_database_privilege(current_user,current_database(),'TEMP') can_create_temp,
                    has_schema_privilege(current_user,'analytics','USAGE') can_use_analytics,
                    has_schema_privilege(current_user,'analytics','CREATE') can_create_analytics,
                    has_schema_privilege(current_user,'public','CREATE') can_create_public,
                    has_table_privilege(current_user,'public.suppliers','SELECT') can_select_canonical,
                    has_table_privilege(current_user,'public.suppliers','INSERT') can_insert_canonical,
                    has_table_privilege(current_user,'public.suppliers','UPDATE') can_update_canonical,
                    has_table_privilege(current_user,'public.suppliers','DELETE') can_delete_canonical,
                    has_table_privilege(current_user,'pg_catalog.pg_roles','SELECT') can_select_role_catalog,
                    has_table_privilege(current_user,'pg_catalog.pg_class','SELECT') can_select_relation_catalog,
                    has_table_privilege(current_user,'information_schema.tables','SELECT') can_select_information_schema,
                    has_function_privilege(current_user,'pg_catalog.pg_sleep(double precision)','EXECUTE') can_sleep,
                    has_function_privilege(current_user,'pg_catalog.pg_read_file(text)','EXECUTE') can_read_file,
                    EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=(SELECT oid FROM pg_roles WHERE rolname=current_user)) has_role_membership
                FROM pg_roles r WHERE r.rolname=current_user
            """)).mappings().one()
            canonical_relations = connection.execute(text("""
                SELECT n.nspname || '.' || c.relname AS object_name,
                    has_table_privilege(current_user,c.oid,'SELECT') AS can_select,
                    has_table_privilege(current_user,c.oid,'INSERT') AS can_insert,
                    has_table_privilege(current_user,c.oid,'UPDATE') AS can_update,
                    has_table_privilege(current_user,c.oid,'DELETE') AS can_delete,
                    has_table_privilege(current_user,c.oid,'TRUNCATE') AS can_truncate,
                    has_table_privilege(current_user,c.oid,'REFERENCES') AS can_reference,
                    has_table_privilege(current_user,c.oid,'TRIGGER') AS can_trigger
                FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')
                ORDER BY c.relname
            """)).mappings().all()
            canonical_sequences = connection.execute(text("""
                SELECT n.nspname || '.' || c.relname AS object_name,
                    has_sequence_privilege(current_user,c.oid,'USAGE') AS can_use,
                    has_sequence_privilege(current_user,c.oid,'SELECT') AS can_select,
                    has_sequence_privilege(current_user,c.oid,'UPDATE') AS can_update
                FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind='S'
                ORDER BY c.relname
            """)).mappings().all()
            public_functions = connection.execute(text("""
                SELECT n.nspname || '.' || p.proname AS object_name
                FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                WHERE n.nspname='public' AND has_function_privilege(current_user,p.oid,'EXECUTE')
                ORDER BY p.proname
            """)).scalars().all()
            views = {}
            for name in sorted(VIEW_COLUMNS):
                views[name] = {
                    "select": bool(connection.execute(text(
                        "SELECT has_table_privilege(current_user,:object,'SELECT')"
                    ), {"object": f"analytics.{name}"}).scalar_one()),
                    "insert": bool(connection.execute(text(
                        "SELECT has_table_privilege(current_user,:object,'INSERT')"
                    ), {"object": f"analytics.{name}"}).scalar_one()),
                    "update": bool(connection.execute(text(
                        "SELECT has_table_privilege(current_user,:object,'UPDATE')"
                    ), {"object": f"analytics.{name}"}).scalar_one()),
                    "delete": bool(connection.execute(text(
                        "SELECT has_table_privilege(current_user,:object,'DELETE')"
                    ), {"object": f"analytics.{name}"}).scalar_one()),
                }
    attrs = dict(identity)
    safe_role = (
        attrs["current_user"] == expected_user
        and not attrs["rolsuper"] and not attrs["rolcreatedb"] and not attrs["rolcreaterole"]
        and not attrs["rolreplication"] and not attrs["rolinherit"] and not attrs["has_role_membership"]
    )
    safe_search_path = attrs["search_path"].replace(" ", "") == "pg_catalog,analytics"
    all_views_select_only = all(v["select"] and not any(v[k] for k in ("insert", "update", "delete")) for v in views.values())
    relation_privileges = [
        {"object_name": row["object_name"], "privileges": [key.removeprefix("can_") for key in (
            "can_select", "can_insert", "can_update", "can_delete", "can_truncate", "can_reference", "can_trigger"
        ) if row[key]]}
        for row in canonical_relations
        if any(row[key] for key in (
            "can_select", "can_insert", "can_update", "can_delete", "can_truncate", "can_reference", "can_trigger"
        ))
    ]
    sequence_privileges = [
        {"object_name": row["object_name"], "privileges": [key.removeprefix("can_") for key in (
            "can_use", "can_select", "can_update"
        ) if row[key]]}
        for row in canonical_sequences
        if any(row[key] for key in ("can_use", "can_select", "can_update"))
    ]
    no_unapproved_application_privileges = (
        not attrs["can_create_in_database"] and not attrs["can_create_temp"]
        and not attrs["can_create_analytics"] and not attrs["can_create_public"]
        and not attrs["can_select_canonical"] and not attrs["can_insert_canonical"]
        and not attrs["can_update_canonical"] and not attrs["can_delete_canonical"]
        and not attrs["can_sleep"] and not attrs["can_read_file"]
        and not relation_privileges and not sequence_privileges and not public_functions
    )
    system_metadata_visibility_disclosed = bool(
        attrs["can_select_role_catalog"] or attrs["can_select_relation_catalog"]
        or attrs["can_select_information_schema"]
    )
    return {
        "current_user": attrs["current_user"],
        "search_path": attrs["search_path"],
        "role_attributes_safe": safe_role,
        "search_path_safe": safe_search_path,
        "connect_allowed": bool(attrs["can_connect"]),
        "transaction_read_only": attrs["transaction_read_only"] == "on",
        "no_unapproved_application_privileges": no_unapproved_application_privileges,
        "system_catalog_select_via_public": bool(attrs["can_select_role_catalog"] or attrs["can_select_relation_catalog"]),
        "information_schema_select_via_public": bool(attrs["can_select_information_schema"]),
        "system_metadata_visibility_disclosed": system_metadata_visibility_disclosed,
        "canonical_relation_privileges": relation_privileges,
        "canonical_sequence_privileges": sequence_privileges,
        "public_function_execute_privileges": list(public_functions),
        "approved_views_select_only": all_views_select_only,
        "views": views,
        "passed": bool(
            safe_role and safe_search_path and attrs["can_connect"]
            and attrs["transaction_read_only"] == "on"
            and no_unapproved_application_privileges and all_views_select_only
        ),
    }
