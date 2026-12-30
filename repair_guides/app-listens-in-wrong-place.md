# The app listens on the wrong port or address

Symptoms: the pod is Running and the logs look normal, but every visit gets "connection
refused". The health checks fail and the pod is not ready.

Check: the logs say where the app listens. Compare the port with the settings. An app that
listens on 127.0.0.1 can only be reached from inside its own container; it must use 0.0.0.0.

Fix: if an update changed the start command, undo the last update.
