-- ============================================================================================
-- READ-ONLY capture of production's `match_knowledge_chunks` (definition, settings, grants, deps).
--
--   >>> DO NOT RUN until the project owner has explicitly approved running it on PRODUCTION
--   >>> (Supabase project `neuro-mas`, ref cnopzywbjkhkcgqyunpu). It has NOT been run.
--
-- What it does: SELECTs from system catalogs only, inside a READ ONLY transaction that is rolled back.
-- What it never does: write, alter, grant, create, read patient rows, or read row contents of any table.
--   (`count(*)` of knowledge_chunks is the only table access; knowledge_chunks holds reference text,
--   not patient data.)
-- How to run (after approval): Dashboard > project neuro-mas > SQL Editor > New query > paste everything
-- below > Run. Save each result grid as a CSV/JSON file named in the comment above it, e.g.
-- `functions-before.json`. The output contains code and settings, no secrets and no patient data.
-- ============================================================================================
begin read only;

-- 1 (functions-before.definition) Full original definition(s). pg_get_functiondef returns the exact
-- CREATE OR REPLACE FUNCTION text, including language, SECURITY mode, volatility and SET search_path.
select p.oid::regprocedure::text           as signature,
       pg_get_functiondef(p.oid)           as definition,
       pg_get_userbyid(p.proowner)         as owner,
       p.prosecdef                         as security_definer,
       p.provolatile                       as volatility,
       p.proconfig                         as function_settings,   -- e.g. search_path
       p.proacl::text                      as acl_raw
from pg_proc p join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'public' and p.proname = 'match_knowledge_chunks';

-- 2 (functions-before.grants) Who can execute it. Expected to be reviewed against the target design:
-- anon and authenticated normally should NOT execute a retrieval function that uses the service key.
select r.rolname,
       has_function_privilege(r.rolname, p.oid, 'EXECUTE') as can_execute
from pg_proc p join pg_namespace n on n.oid = p.pronamespace
cross join (select rolname from pg_roles where rolname in ('anon','authenticated','service_role','postgres')) r
where n.nspname = 'public' and p.proname = 'match_knowledge_chunks'
order by r.rolname;

-- 3 (functions-before.extensions) Extensions and where they live (the function's `vector` type and
-- `<=>` operator come from here; the schema matters for search_path).
select e.extname, e.extversion, e.extnamespace::regnamespace::text as schema
from pg_extension e order by 1;

-- 4 (functions-before.table) The table the function reads: columns and types (no row data).
select a.attnum, a.attname, format_type(a.atttypid, a.atttypmod) as type, a.attnotnull
from pg_attribute a
where a.attrelid = 'public.knowledge_chunks'::regclass and a.attnum > 0 and not a.attisdropped
order by a.attnum;

-- 5 (functions-before.indexes) Index definitions on that table. A vector index (hnsw / ivfflat) and its
-- operator class are part of making the function fast and are carried by schema.sql.
select indexname, indexdef from pg_indexes where schemaname = 'public' and tablename = 'knowledge_chunks';

-- 6 (functions-before.policies) RLS on the table.
select policyname, cmd, roles::text, qual, with_check
from pg_policies where schemaname = 'public' and tablename = 'knowledge_chunks';

-- 7 (functions-before.other-public-functions) Names only: any helper functions the definition might call.
select p.oid::regprocedure::text as signature, pg_get_userbyid(p.proowner) as owner
from pg_proc p join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'public' and p.prokind in ('f','p')
  and not exists (select 1 from pg_depend d where d.objid = p.oid and d.deptype = 'e')   -- skip extension-owned (pgvector) functions
order by 1;

-- 8 (functions-before.rowcount) Only a count, to size the test fixture. No content.
select count(*) as knowledge_chunks_rows from public.knowledge_chunks;

rollback;
