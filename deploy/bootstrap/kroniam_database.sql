-- Runs once, when the image creates the cluster of KronIAM. psql reads the password from its
-- file, so it never appears in a command line.
\set ON_ERROR_STOP on
\set password `cat /run/kronflow/password`
-- A failed statement would otherwise be logged with its password.
SET log_min_error_statement = panic;
CREATE ROLE kroniam LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'password';
CREATE DATABASE kroniam OWNER kroniam;
REVOKE ALL ON DATABASE kroniam FROM PUBLIC;
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
