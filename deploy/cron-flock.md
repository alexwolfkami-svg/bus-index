# cron + flock alternative (no systemd)

The recorder is a long-running process, so systemd (or another supervisor) is
the natural fit. If you can't use systemd, you can instead have cron *keep it
alive* every minute, using `flock` to guarantee only one copy ever runs — a new
cron invocation simply exits if the recorder is already up.

`crontab -e`:

```cron
* * * * * /usr/bin/flock -n /tmp/busawful.lock /opt/busawful/.venv/bin/python -m busawful.recorder >> /opt/busawful/logs/cron.out 2>&1
```

- `flock -n` acquires the lock non-blockingly; if the recorder is already
  running (lock held), the new attempt exits immediately. If it died, the next
  minute's cron restarts it.
- The recorder is resumable: it only ever writes brand-new part files, so a
  restart never clobbers existing data.
- On macOS, `flock` isn't built in — install it (`brew install flock`) or use
  the systemd approach on a Linux host, which is preferred for real collection.
