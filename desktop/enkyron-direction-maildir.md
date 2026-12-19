# Direction → Evolution on Debian

Run as the Debian owner of the Resend configuration. This opt-in copy trusts the local OS
account and its PostgreSQL access. It creates readable files outside the
ENKYRON login boundary, including local mail indexes and potentially backups.
Use only on a private workstation. Reuses the private Resend read configuration. No SMTP key, database migration or MX change.

Run `node desktop/enkyron-direction-maildir.mjs` from the checkout. The script
checks the local Direction read grant in arl_local via the Debian socket.
It fetches messages directly from the Resend Direction Inbox with GET requests.
No local mail tables are consulted. Check failed is zero. Only inbound messages
still in the provider Inbox qualify. Provider filing can differ from ENKYRON. A reconstructed plain text copy retains sender,
recipients, reply address, date and message ID where available. It is not
original MIME or proof of sender identity. HTML, attachments, sent messages
and other folders are excluded. No messages are sent.

In Evolution edit ARL — Direction under Preferences → Mail Accounts.
Under Receiving Email select Maildir-format mail directories and point Path
to the printed ARL-Direction directory, not its new subdirectory. Keep SMTP
and the signature. Check Send / Receive. If the receiving type is locked,
keep the working sending account and add a separate local Maildir account.

Repeat to receive new messages directly from Resend. The copy is one-way.
Read status, local moves and deletion do not propagate. The private
~/.arl-direction-delivered directory records delivered IDs, even after deletion.
Deleting an original does not erase its copy. Do not remove the ledger while syncing.

## Optional automatic copying

For a checkout at ~/agent-risk-layer with node on the user service PATH, after the manual test:

```sh
cd ~/agent-risk-layer &&
mkdir -p ~/.config/systemd/user &&
systemctl --user link "$PWD"/desktop/enkyron-direction-maildir.{service,timer} &&
systemctl --user daemon-reload &&
systemctl --user enable --now enkyron-direction-maildir.timer
```

Inspect with `journalctl --user -u enkyron-direction-maildir.service -n 10`.
Stop with `systemctl --user disable --now enkyron-direction-maildir.timer`.
This timer checks Resend every five minutes with the desktop app closed.
The local access database must be available. Evolution may require a refresh.

## Test

Run `node --test tests/enkyron-direction-maildir.test.mjs` with a simulated
Resend transport, a grant-only database stub and a temporary Maildir.
