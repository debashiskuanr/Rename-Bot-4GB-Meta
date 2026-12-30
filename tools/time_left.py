"""Progress, speed, server and days left. Only reads.   python3 tools/time_left.py   (another number of hours: python3 tools/time_left.py 12)"""
import collections, datetime, os, re, sqlite3, subprocess, sys, time

hours, now = float(sys.argv[1]) if len(sys.argv) > 1 else 3, time.time()
run = lambda *cmd: subprocess.run(cmd, capture_output=True, text=True, errors="replace").stdout
GB = {"B": 2**-30, "KB": 2**-20, "MB": 2**-10, "GB": 1}
size, done, status, waits, errors, warn, busy = {}, [], [], 0, 0, "", []
for line in run("journalctl", "-u", "renamebot", "--no-pager", "-o", "short-unix", f"--since=@{now - hours * 3600 - 7200:.0f}").splitlines():
    if not re.match(r"\d+\.\d+ ", line):
        continue
    at = float(line.split()[0])
    if s := re.search(r"#(\d+) .*?: (?:takes .*?\(|downloaded |uploading .*? of )([\d.]+) +(B|KB|MB|GB)\b", line):
        size[s[1]] = float(s[2]) * GB[s[3]]
    if at < now - hours * 3600:
        continue
    if s := re.search(r"#(\d+) (.+?): DONE in", line):
        done.append((s[2], size.get(s[1], 0)))
    if s := re.search(r"STATUS copied (\d+) of (\d+).*?renamed (\d+) of (\d+) chosen, (\d+) waiting, (\d+) failed \| (\d+ of \d+) helpers", line):
        status.append((at, s))
    waits += "asks to wait" in line
    errors += " ERROR " in line
    if "\u26a0" in line:
        warn = f"{(now - at) / 60:.0f} minutes ago: " + line[line.index("\u26a0"):]
    if s := re.search(r"in the last 5 min (\d+)% busy", line):
        busy.append(int(s[1]))

db = sqlite3.connect("file:/root/bot/data/library.db?mode=ro", uri=True)
left = {big: (n, gb) for big, n, gb in db.execute(
    "select size > 2097152000, count(*), sum(size) / 1073741824.0 from files where rename = 1 and error is null group by 1")}
print(f"\n=== {time.strftime('%d %b %H:%M', time.gmtime(now))} UTC ===\n\nPROGRESS")
if status:
    s, old = status[-1][1], status[0][1]
    new = int(s[1]) - int(old[1])
    print(f"  Copied   {int(s[1]):>8,} of {int(s[2]):,} ({int(s[1]) / int(s[2]):.1%}), {new:+,} in this time" + ("" if new > 0 else "  <- copying stands still, or files were taken out of the list"))
    print(f"  Renamed  {int(s[3]):>8,} of {int(s[4]):,} ({int(s[3]) / int(s[4]):.1%}), {s[5]} waiting in the queue, {s[6]} failed")
    print(f"  Helpers  {s[7]} work")
else:
    print("  No STATUS line in this time. Does the bot run?")

rate = lambda gb: gb * 1024 / hours / 3600
print(f"\nSPEED (last {hours:g} hours)")
kind = {b: [g for _, g in done if (g > 1.955) == bool(b)] for b in (0, 1)}
for b, name in ((0, "Up to 2 GB"), (1, "Over 2 GB")):
    print(f"  {name:<11}{len(kind[b]):>5} files {sum(kind[b]):>7,.0f} GB {rate(sum(kind[b])):>6.1f} MB/s")
print(f"  {'Together':<11}{len(done):>5} files {sum(g for _, g in done):>7,.0f} GB {rate(sum(g for _, g in done)):>6.1f} MB/s = {sum(g for _, g in done) / hours * 24:,.0f} GB a day")
each = collections.defaultdict(list)
for who, g in done:
    each[who].append(g)
for who, v in sorted(each.items(), key=lambda x: -sum(x[1])):
    print(f"    {who:<24}{len(v):>4} files {sum(v):>6,.0f} GB {rate(sum(v)):>5.1f} MB/s")

print("\nTIME LEFT (at this speed)")
for b, name in ((0, "Up to 2 GB"), (1, "Over 2 GB")):
    n, gb = left.get(b, (0, 0))
    a_day = sum(kind[b]) / hours * 24
    when = f"{gb / a_day:,.0f} days, until {datetime.date.today() + datetime.timedelta(gb / a_day):%d %b %Y}" if a_day else "no finished file in this time, try more hours"
    print(f"  {name:<11}{n:>8,} files {gb:>8,.0f} GB: {when}")

def look():
    cpu = [int(x) for x in open("/proc/stat").readline().split()[1:9]]
    net = [[int(x) for x in l.split(":")[1].split()] for l in open("/proc/net/dev") if ":" in l and l.split(":")[0].strip() != "lo"]
    return cpu, sum(x[0] for x in net), sum(x[8] for x in net)

(a, i, o), _ = look(), time.sleep(10)
b, i2, o2 = look()
t = [y - x for x, y in zip(a, b)]
mem = {l.split(":")[0]: int(l.split()[1]) / 1048576 for l in open("/proc/meminfo")}
disk = os.statvfs("/root/bot")
print(f"""
SERVER (10 seconds)
  Bot        {run("systemctl", "is-active", "renamebot").strip()}, since {run("systemctl", "show", "renamebot", "-p", "ActiveEnterTimestamp", "--value").strip()}
  Processor  {100 - (t[3] + t[4]) * 100 / sum(t):.0f}% busy, {t[4] * 100 / sum(t):.0f}% waits for the disk, {t[7] * 100 / sum(t):.0f}% taken away by AWS
             in the last {hours:g} hours: {f"{sum(busy) / len(busy):.0f}% on average, {max(busy)}% at most, {sum(b >= 85 for b in busy)} of {len(busy)} minutes at 85% or more" if busy else "not known"}
  Memory     {mem["MemAvailable"]:.1f} of {mem["MemTotal"]:.1f} GB free
  Storage    {disk.f_bavail * disk.f_frsize / 2**30:.0f} of {disk.f_blocks * disk.f_frsize / 2**30:.0f} GB free
  Network    in {(i2 - i) / 10485760:.0f} MB/s, out {(o2 - o) / 10485760:.0f} MB/s
  Telegram   {waits} times "wait" in {hours:g} hours, {errors} errors in the log
  Last warning  {warn or "none"}""")
