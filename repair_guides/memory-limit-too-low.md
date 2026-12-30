# The memory limit is too low

Symptoms: OOMKilled, exit code 137. The app is killed right away or as soon as it gets
busy, often with empty logs. Memory stays level when the app has enough room.

Check: compare the limit with the memory the app normally uses.

Fix: if an update lowered the limit, undo it or raise the limit. If it was always too low,
raise the limit to about twice what the app normally uses.
