-- Run as a role authorised to create a dedicated demo database, or use an existing sandbox.
CREATE DATABASE IF NOT EXISTS SALES_ANALYTICS;
CREATE SCHEMA IF NOT EXISTS SALES_ANALYTICS.SALES_DEMO;
CREATE SCHEMA IF NOT EXISTS SALES_ANALYTICS.SALES_DEMO_BRONZE;
CREATE SCHEMA IF NOT EXISTS SALES_ANALYTICS.SALES_DEMO_SILVER;
CREATE SCHEMA IF NOT EXISTS SALES_ANALYTICS.SALES_DEMO_GOLD;
-- The deployment role needs USAGE on warehouse/database/schemas, SELECT on gold tables,
-- and CREATE SEMANTIC VIEW (plus ownership for replacement) in the target gold schema.
-- Adapt grants and names to your own sandbox. No ACCOUNTADMIN requirement.
