"""The connections that download from Telegram, for 30 seconds: how fast they are and how long they wait. Only reads."""
import re, subprocess, time
seen, start = {}, time.time()
while time.time() - start < 30:
    for l in subprocess.run(["ss", "-tinHO", "state", "established"], capture_output=True, text=True).stdout.splitlines():
        m = re.search(r"(\S+:\d+)\s+((?:149\.154|91\.108|91\.105)\.\d+\.\d+):\d+.*?bytes_received:(\d+)", l)
        if m: seen.setdefault((m[1], m[2]), []).append(int(m[3]))
    time.sleep(.5)
rows = []
for (_, ip), b in seen.items():
    steps = [y - x for x, y in zip(b, b[1:])]
    busy = sum(s > 0 for s in steps)
    if sum(steps) > 2**18: rows.append((sum(steps) / 2**20, busy * 100 / len(steps), sum(steps) / 2**20 / busy / .5, len(b) / 2, ip))
print("MB in 30 s | busy % of the time | MB/s while busy | seconds open | Telegram server")
for r in sorted(rows): print("%8.1f | %3.0f%% | %5.2f | %3.0f | %s" % r)
print(len(rows), "connections download,", sum(r[1] > 70 and r[2] < .5 for r in rows), "are slow all the time,", sum(r[1] < 40 for r in rows), "mostly wait")
