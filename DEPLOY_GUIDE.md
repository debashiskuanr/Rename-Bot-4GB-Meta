# Deploy the bot from GitHub

For the AWS server: the bot is in `/root/bot`, its service is `renamebot`, and you are logged in as root in Termius.
You need no tar file any more. Part A or B is done once, part C is for every update.

| | Private repository | Public repository |
|---|---|---|
| Who can read the code | only you | everyone |
| What the server needs | a read-only key (part A) | nothing (part B) |
| Updates | the same (part C) | the same (part C) |

GitHub never gets or changes `.env`, `data/`, `downloads/` and `*.session`. They stay on the server.

## First: install the programs (once, before A or B)

```bash
apt-get update && NEEDRESTART_MODE=l DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends git mkvtoolnix && mkvpropedit --version
```

The bot can keep running. The last line must start with `mkvpropedit v`. With `mkvtoolnix` the bot changes the metadata
inside MKV files without copying them. Without it the bot still works, but slower.

## A. Private repository (once)

**A1. Make a key on the server.** It can only read this one repository.

```bash
mkdir -p -m 700 /root/.ssh
ssh-keygen -q -t ed25519 -N "" -C bot-server -f /root/.ssh/github_bot
cat /root/.ssh/github_bot.pub
```

**A2. Give it to GitHub.** Copy the printed line (it starts with `ssh-ed25519`). On GitHub open the repository, then
**Settings → Deploy keys → Add deploy key**. Title: `bot-server`. Paste the line and leave **Allow write access** off.
Never copy the file without `.pub`: that is the secret half.

**A3. Connect the folder.** This changes no file of the bot.

```bash
cd /root/bot && git init -q -b main
git config core.sshCommand "ssh -i /root/.ssh/github_bot -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
git remote add origin git@github.com:debashiskuanr/Rename-Bot-4GB-Meta.git
git fetch -q origin main && echo CONNECTED
```

It must say `CONNECTED`. Then go on with "First switch".

## B. Public repository (once)

No key is needed:

```bash
cd /root/bot && git init -q -b main
git remote add origin https://github.com/debashiskuanr/Rename-Bot-4GB-Meta.git
git fetch -q origin main && echo CONNECTED
```

If the server is already connected with a key (part A), change only the address:

```bash
git -C /root/bot remote set-url origin https://github.com/debashiskuanr/Rename-Bot-4GB-Meta.git
```

## First switch from the tar file (once, after A or B)

**1. Save the code of now**, then compare it with GitHub. The bot keeps running and no file changes.

```bash
cd /root/bot && (umask 077; tar czf /root/bot_before.tgz --exclude=./downloads --exclude=./data --exclude=./venv --exclude=./.git .)
git reset -q origin/main
git -c core.fileMode=false diff --ignore-cr-at-eol --stat; git status --short | grep '^??'
```

The list shows the files that GitHub will change. Lines with `??` exist only on the server and stay there.
`??` in front of `venv/` is normal. `??` in front of a `.py` file is an old file: ask before you delete it.

**2. Take the version from GitHub and restart.** Files in progress start again, none are lost.

```bash
git -C /root/bot reset -q --hard origin/main && systemctl restart renamebot && sleep 10 && systemctl is-active renamebot
```

It must say `active`. If not, go back to the saved code:

```bash
tar xzf /root/bot_before.tgz -C /root/bot && systemctl restart renamebot
```

**3. Make the update command:**

```bash
cat > /root/update.sh <<'EOF'
#!/bin/bash
# newest version: bash /root/update.sh      an older one: bash /root/update.sh 0f2f45a
set -e
cd /root/bot
git fetch -q origin main
new=$(git rev-parse --verify "${1:-origin/main}^{commit}")
old=$(git rev-parse HEAD)
[ "$new" = "$old" ] && { echo "Already on this version: $(git log -1 --oneline)"; exit 0; }
if ! git diff --quiet HEAD "$new" -- requirements.txt; then
    git show "$new:requirements.txt" > /tmp/requirements.txt
    python=$(systemctl show renamebot -p ExecStart --value | grep -o 'path=[^ ;]*' | cut -d= -f2)
    "$python" -m pip install -q -r /tmp/requirements.txt
fi
git reset -q --hard "$new"
systemctl restart renamebot
sleep 10
echo "Bot: $(systemctl is-active renamebot), version: $(git log -1 --oneline)"
echo "To go back: bash /root/update.sh ${old:0:7}"
EOF
bash /root/update.sh
```

It should say `Already on this version`.

## C. Every update

1. The new code is pushed to `main` on GitHub.
2. In Termius:

```bash
bash /root/update.sh
```

It gets the code, installs new Python packages if there are any, restarts the bot and prints the command to go back.
Without a new version it does nothing and doesn't restart the bot.

- Don't edit code files on the server: the next update overwrites them.
- System programs such as `ffmpeg` and `mkvtoolnix` don't come from GitHub. They stay installed after updates and restarts.

## D. New server

1. `apt-get update && apt-get install -y git ffmpeg mkvtoolnix python3-venv`
2. `mkdir -p /root/bot`, then part A or B, then `git -C /root/bot reset -q --hard origin/main`
3. Stop the bot on the old server: `systemctl disable --now renamebot`. The same bot must never run twice.
4. With Termius file transfer, copy `/root/bot/.env` and the folder `/root/bot/data` from the old server to the new one.
5. Install the packages and the service:

```bash
cd /root/bot && chmod 600 .env && python3 -m venv venv && venv/bin/pip install -q -r requirements.txt && echo "INSTALL OK"
cat > /etc/systemd/system/renamebot.service <<'EOF'
[Unit]
After=network-online.target
Wants=network-online.target
[Service]
WorkingDirectory=/root/bot
ExecStart=/root/bot/venv/bin/python bot.py
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload && systemctl enable --now renamebot
```

6. Make the update command (step 3 of "First switch").

## Problems

| Message | What to do |
|---|---|
| `Permission denied (publickey)` | The key is missing in **Settings → Deploy keys** of the repository (A2) |
| `Repository not found` | Wrong address, or the key was added to another repository |
| `dubious ownership` | `git config --global --add safe.directory /root/bot` |
| `remote origin already exists` | The folder is already connected. Use `git remote set-url origin ADDRESS` instead of `add` |
| `Bot: activating` after an update | The bot can't start: `journalctl -u renamebot -n 30 --no-pager`, then go back |
