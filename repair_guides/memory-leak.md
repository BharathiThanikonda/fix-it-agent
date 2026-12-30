# The app has a memory leak

Symptoms: OOMKilled, exit code 137, again and again. Memory climbs steadily after every
start and never levels off, until the app is killed.

Check: look at memory over time. A normal app climbs at the start and then stays level.

Fix: do not raise the memory limit, because that only delays the next crash. If an update
brought the leak, undo it. Otherwise a person must fix the code.
