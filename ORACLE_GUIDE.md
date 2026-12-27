# Oracle Server Guide

How the rename bot runs on the free Oracle server, how to update it, and how to set it up again.

> Never put passwords, tokens, `.env` values, session strings or private keys in this file.

## 1. Server details

| | |
|---|---|
| Provider | Oracle Cloud, Always Free |
| Region | India South (Hyderabad) |
| Name | `instance-20261227-1328` |
| Type | `VM.Standard.E2.1.Micro` (AMD, 1 GB RAM) |
| System | Ubuntu 24.04 |
| Disk | About 45 GB, including 4 GB used as extra memory (swap) |
| Public address | `YOUR_SERVER_IP` |
| User | `ubuntu` |
| Login key on the PC | `C:\Users\YourName\.ssh\rename_bot_oracle` |

Files on the server:

| Path | What it is |
|---|---|
| `~/bot` | The bot's code, connected to GitHub |
| `~/bot/.env` | The bot's settings (secret, not on GitHub) |
| `~/bot/venv` | Python packages |
| `~/deploy.sh` | Update script |
| `/etc/systemd/system/renamebot.service` | Keeps the bot running |
| `~/.ssh/github_deploy` | Lets the server read the GitHub repo |
| `~/.ssh/deploy_button` | Key used by the GitHub button (can only run `deploy.sh`) |

## 2. Log in and out

On the PC, in PowerShell:

```powershell
ssh -i $HOME\.ssh\rename_bot_oracle ubuntu@YOUR_SERVER_IP
```

| The line starts with | You are on |
|---|---|
| `PS C:\Users\...` | The PC |
| `ubuntu@instance-...` | The server |

Type `exit` to leave the server. The bot keeps running when you log out or lose the connection.

## 3. Update the bot

1. Push the changes to `main`:

   ```powershell
   git push origin main
   ```

2. On GitHub: **Actions → Deploy to Oracle → Run workflow**.
3. Wait for the green tick and the bot's "started successfully" message.

Updating restarts the bot, so do it when it isn't working on a file.

To update without GitHub's button, run this on the server:

```bash
~/deploy.sh
```

If an update breaks the bot, undo the last commit on the PC, then press **Run workflow** again:

```powershell
git revert HEAD
git push origin main
```

## 4. Everyday commands (on the server)

| To do this | Run |
|---|---|
| See if the bot is running | `systemctl is-active renamebot` |
| See the last log lines | `journalctl -u renamebot -n 30 --no-pager` |
| Watch the log live (Ctrl+C to leave) | `journalctl -u renamebot -f` |
| Restart the bot | `sudo systemctl restart renamebot` |
| Stop the bot | `sudo systemctl stop renamebot` |
| Start the bot | `sudo systemctl start renamebot` |
| Check free disk space | `df -h /` |
| Check memory | `free -h` |

## 5. Change the settings (`.env`)

GitHub doesn't carry `.env`. Edit it on the PC, then send it from the project folder:

```powershell
scp -i $HOME\.ssh\rename_bot_oracle .env ubuntu@YOUR_SERVER_IP:bot/.env
```

Then restart the bot on the server:

```bash
sudo systemctl restart renamebot
```

**File size:** 2 GB per file while `STRING_SESSION` is empty. Files up to 4 GB need a session from a Telegram Premium account. Create it on the PC with `string_generator.py` and put it only in `.env`.

## 6. Install server updates

Do this now and then, when the bot isn't busy:

```bash
sudo apt update && sudo apt upgrade -y
sudo reboot
```

The bot starts by itself after the reboot. Don't run `do-release-upgrade`: it changes the Ubuntu version and could break the bot's setup.

## 7. Stay free

- Don't click **Upgrade** in Oracle.
- Only create resources marked **Always Free**. The free disk allowance is 200 GB in total.
- Oracle's cost estimate can show about $2.76 a month for the disk. It doesn't count the free allowance.
- Oracle can take back a free server that stays almost idle for 7 days.
- Check **Billing & Cost Management → Cost Analysis** now and then. It should show no costs.

## 8. Limits and safety

- With 1 GB of RAM, send one file at a time and don't use the AI language detection button.
- Free disk space should be at least 2.2 times the file size, plus 300 MB.
- Run only one copy of the bot. Don't start it on the PC or Colab while the server runs it.
- Keep a private backup of `C:\Users\YourName\.ssh\rename_bot_oracle`. Never share it.
- If a session string leaks, end it in Telegram: **Settings → Devices**.
- Use the bot for files you own or have permission to share.

## 9. Fix common problems

| Problem | What to do |
|---|---|
| `Identity file ... not accessible` | You ran the PC login command on the server. Type `no`; you're already logged in. |
| `Connection reset` | Only the login window dropped. Log in again. |
| Login times out | Check in Oracle that the server is **Running** and its public address is the same. |
| Bot doesn't answer | Check `systemctl is-active renamebot`, then read the log. |
| `No module named 'pkg_resources'` | Run `~/bot/venv/bin/pip install "setuptools<81"`, then restart the bot. |
| GitHub run is red | Open the run and read the error, then try `~/deploy.sh` on the server. |
| `Permission denied (publickey)` from GitHub | Check the `oracle-server` key in the repo's **Settings → Deploy keys**. |
| Disk is full | Stop the bot, look in `~/bot/downloads` for leftover files, then start it again. |

## 10. Set up a new server

Use this if the server is lost or replaced. Replace `NEW_IP` with the new public address.

### 10.1 Create it in Oracle

1. **Compute → Instances → Create instance**.
2. Image: **Canonical Ubuntu 24.04**.
3. Shape: `VM.Standard.E2.1.Micro`, or `VM.Standard.A1.Flex` with 2 OCPU and 12 GB if available. It must say **Always Free-eligible**.
4. Network: a new network with a public subnet.
5. SSH keys: paste the contents of `C:\Users\YourName\.ssh\rename_bot_oracle.pub`.
6. Keep the default disk and click **Create**.
7. If it has no public address: open the server's **Networking** tab → its network card → **IP administration** → **⋯ → Edit** → **Ephemeral public IP** → **Update**.

"Out of capacity" means Oracle has no free servers of that type right now. Try again later.

### 10.2 Send the settings from the PC

```powershell
scp -i $HOME\.ssh\rename_bot_oracle .env ubuntu@NEW_IP:
```

### 10.3 Prepare the server

Log in, then run:

```bash
sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
sudo apt update && sudo apt install -y ffmpeg python3-venv git
ssh-keygen -t ed25519 -N "" -f ~/.ssh/github_deploy
cat ~/.ssh/github_deploy.pub
```

Add the printed line on GitHub: **Settings → Deploy keys → Add deploy key**. Leave **Allow write access** off.

### 10.4 Install the bot

```bash
mkdir -p ~/bot && cd ~/bot && git init -b main
git config core.sshCommand "ssh -i ~/.ssh/github_deploy -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
git remote add origin git@github.com:debashiskuanr/Rename-Bot-4GB-Meta.git
git fetch origin main && git reset --hard origin/main
mv ~/.env ~/bot/.env && chmod 600 ~/bot/.env
python3 -m venv venv
venv/bin/pip install -r requirements.txt && echo "INSTALL OK"
```

### 10.5 Start it

```bash
sudo tee /etc/systemd/system/renamebot.service >/dev/null <<'EOF'
[Unit]
After=network-online.target
Wants=network-online.target
[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/bot
ExecStart=/home/ubuntu/bot/venv/bin/python bot.py
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now renamebot
```

### 10.6 Create the update script

```bash
cat > ~/deploy.sh <<'EOF'
#!/bin/bash
set -e
cd ~/bot
git fetch -q origin main
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] && { echo "Already up to date"; exit 0; }
git show origin/main:requirements.txt > /tmp/requirements.txt
venv/bin/pip install -q -r /tmp/requirements.txt
git reset -q --hard origin/main
sudo systemctl restart renamebot
echo "Updated to $(git log -1 --oneline)"
EOF
chmod +x ~/deploy.sh
~/deploy.sh
```

### 10.7 Connect the GitHub button

```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/deploy_button
echo "restrict,command=\"/home/ubuntu/deploy.sh\" $(cat ~/.ssh/deploy_button.pub)" >> ~/.ssh/authorized_keys
cat ~/.ssh/deploy_button
```

1. Copy the whole private key into the GitHub secret `DEPLOY_KEY`: **Settings → Secrets and variables → Actions**. Paste it nowhere else, then type `clear`.
2. Put the new address in `.github/workflows/deploy.yml`, commit and push.
3. Press **Run workflow** to test it.
