# A ConfigMap or Secret is missing

Symptoms: a pod shows CreateContainerConfigError, and events say that a configmap or a
secret was not found. There are no logs, because the container never started.

Check: find the missing name in the config, and see if the last update added it.

Fix: if an update added the reference, undo the last update. Otherwise a person must create
the missing ConfigMap or Secret. Never guess what should be in a secret.
