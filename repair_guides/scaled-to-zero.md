# The app is set to zero pods

Symptoms: no pods at all, and the deployment wants 0. There are no errors.

Check: events say who or what scaled it down, and when. It may be on purpose.

Fix: a person must decide whether to scale it up again. A restart or an undo does not
change the number of pods.
