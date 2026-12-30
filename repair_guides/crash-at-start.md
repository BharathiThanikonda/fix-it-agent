# The app crashes as soon as it starts

Symptoms: CrashLoopBackOff, restarts going up, exit code 1 or 2, or "executable file not
found".

Check: CrashLoopBackOff only says that it keeps crashing, not why. Read the previous logs.
Common causes are a wrong start command and a missing or misspelled environment variable.

Fix: if an update changed the command or the variable, undo the last update. A restart
does not help, because the same mistake happens again. If this is the first version, a
person must correct the setting.
