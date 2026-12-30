# The app is frozen or stuck

Symptoms: the pod is Running with no restarts, but it is not ready. Health checks time
out ("context deadline exceeded"), or fail while the logs talk about stuck workers. It
worked before, and nothing was changed.

Check: visit the pod directly. "Connection refused" means nothing listens on that port,
which is a settings problem. No answer at all means the app is there but frozen. Events
from the first seconds after a start often say "connection refused", and that is normal.

Fix: restart the app. That gets it working again now. Also tell a person, because the
code may have a bug, and a liveness check would restart it automatically next time.
