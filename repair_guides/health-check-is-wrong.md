# A health check points to the wrong place

Symptoms: the health check fails with a 404, or with "connection refused" on a port the
app does not use, while the app itself works. A wrong readiness check keeps the pod at 0/1
without restarts. A wrong liveness check restarts a healthy app again and again.

Check: compare the path and port of the health checks with the ones the app really uses.

Fix: if an update changed the check, undo the last update. Restarting does not help.
