-- 由 PostgreSQL 镜像在空数据卷首次启动时执行。应用使用普通登录角色。
\getenv app_user DB_USERNAME
\getenv app_password DB_PASSWORD

BEGIN;
CREATE SCHEMA extensions;
CREATE EXTENSION vector WITH SCHEMA extensions;

CREATE ROLE :"app_user" LOGIN;
ALTER ROLE :"app_user" PASSWORD :'app_password';
GRANT USAGE, CREATE ON SCHEMA public TO :"app_user";
GRANT USAGE ON SCHEMA extensions TO :"app_user";
ALTER ROLE :"app_user" SET search_path = public, extensions;
COMMIT;
