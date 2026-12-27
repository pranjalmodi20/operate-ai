-- Optional GitHub webhook at 0017_integrations. The API validates the provider
-- signature before it calls the routine. Only the definer can access receipts.
GRANT EXECUTE ON FUNCTION public.queue_github_delivery(uuid, bigint, bigint) TO operate_api;
