-- Optional seed data for the local Supabase stack. `supabase db reset` runs this file
-- after the migrations. Sleepwalker needs no seed rows; uncomment what you want.

-- Change the credits each new user receives once after sign-up (0 turns the grant off)
-- and the saved test limit per user (NULL means no limit).
-- update public.instance_settings set signup_credit_grant = 1000000, max_tests_per_user = 100;

-- Reject sign-ups from an email domain, for example a disposable email provider.
-- insert into public.email_domain_blocklist (domain, source, enforced, note)
-- values ('disposable.example', 'manual', true, 'Disposable email provider');
