# The service does not reach the pods

Symptoms: the pods are ready and healthy, but visits through the service fail, or the
service does not exist.

Check: if the service lists no pods, its selector does not match the pods' labels. If it
lists pods but visits are refused, its target port is wrong.

Fix: a person must correct the service. Undoing the deployment does not help, because the
service is separate from it. A restart does not help either.
