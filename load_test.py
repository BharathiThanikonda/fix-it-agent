"""Sends many requests to an app and reports how fast it answers.

Runs inside the cluster, so the requests are shared between all the pods:

  kubectl --context kind-fixit run load --rm -i --restart=Never --image=demo-app:v1 -- \
    python - http://demo/ 90 < load_test.py

The two values are the address and the number of seconds.
"""

import sys
import threading
import time
import urllib.request

USERS = 10  # pretend users, each sending one request after another


def main():
    url, seconds = sys.argv[1], int(sys.argv[2])
    end = time.time() + seconds
    times, errors = [], []

    def user():
        while time.time() < end:
            start = time.time()
            try:
                # A new connection each time, so every request can reach a different pod
                with urllib.request.urlopen(url, timeout=5) as answer:
                    answer.read()
                times.append(time.time() - start)
            except OSError as error:
                errors.append(str(error))
                time.sleep(0.1)

    print(f"{USERS} users for {seconds} seconds: {url}", flush=True)
    users = [threading.Thread(target=user) for _ in range(USERS)]
    for thread in users:
        thread.start()
    for thread in users:
        thread.join()

    times.sort()
    print(f"Requests answered: {len(times)} ({len(times) / seconds:.0f} a second)")
    print(f"Errors: {len(errors)} {errors[:1] or ''}")
    if times:
        print(f"Half were faster than {times[len(times) // 2] * 1000:.0f} ms")
        print(f"95% were faster than {times[int(len(times) * 0.95)] * 1000:.0f} ms")


if __name__ == "__main__":
    main()
