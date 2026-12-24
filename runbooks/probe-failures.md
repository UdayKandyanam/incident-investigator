# Probe failures

## Symptoms

A pod is Running but never becomes ready, or its container keeps
restarting even though the process starts fine. The kubelet reports
Unhealthy events: "Liveness probe failed" when the liveness probe
fails, and "Readiness probe failed" when the readiness probe fails.
A failed liveness probe kills the container, so the restart count
climbs. A failed readiness probe leaves the container running but
takes the pod out of service, so the deployment shows ready replicas
below the replica count while the pod itself looks alive.

## Checks

Read the probe response first. A liveness probe that returns HTTP
500 means the endpoint is up but the application behind it is
unhealthy, which is an application problem, not a probe problem. A
probe that times out usually means the process is too slow to answer
or is stuck, often because it is still starting up or is blocked on
a dependency that has not answered yet.

Check the probe settings in the deployment: the path, the port, and
the timeout. A probe that calls the wrong path returns 404 on every
check. A probe with a timeout shorter than a cold start fails on
every fresh pod and passes only after the process has warmed up.
Compare the probe path with the endpoint the application actually
serves, and call the endpoint by hand from inside the pod to see
what it returns.

Check what changed. A probe that starts failing right after a
deployment is usually the new build: an endpoint that moved, a
health check that now needs a database the pod cannot reach, or a
startup time that grew past the probe timeout. A probe that fails
with no deployment is usually a dependency that went away.

## Fix

Fix the endpoint or the probe, not the restart count. If the
endpoint is wrong, correct the path or port. If the application is
slow to start, raise the initial delay or the timeout so the probe
waits for a real answer instead of killing a healthy process. If
the health endpoint depends on a database, make it report the
application itself and keep the dependency check in a separate
readiness gate. Roll back the deployment if the probe began failing
with the latest release. The sample checkout-api, for example,
answers its probe with HTTP 500, so the fix starts in the
application code behind that endpoint, not in the probe settings.
Watch the pod become ready and stay ready for ten minutes before
calling it resolved.

## Prevention

Give every probe a timeout the application can meet on a cold start,
and keep liveness probes cheap: a liveness probe should answer
whether the process is alive, not whether every dependency is up.
A liveness probe that checks a database kills the container every
time the database hiccups. Test the probe endpoint as part of the
release check, so a moved or renamed endpoint is caught before the
deployment reaches production.
