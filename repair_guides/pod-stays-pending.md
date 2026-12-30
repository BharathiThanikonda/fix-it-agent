# A pod stays Pending

Symptoms: a pod is Pending and was never placed on a node. Events say FailedScheduling,
"Insufficient cpu", "Insufficient memory" or "didn't match node selector".

Check: compare what the pod asks for with what the nodes have.

Fix: if an update raised the request or added a node rule, undo the last update. A restart
does not help.
