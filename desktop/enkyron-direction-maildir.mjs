// Explicit Debian operator export. No provider access or changes to ENKYRON.
import {userInfo} from 'node:os';
import {join, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {existsSync, lstatSync, mkdirSync, linkSync, writeFileSync, unlinkSync,
        readdirSync, mkdtempSync, rmdirSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import pg from 'pg';

const converter = fileURLToPath(new URL('./enkyron_direction_message.py', import.meta.url));
function privateDir(path) {
  if (!existsSync(path)) mkdirSync(path,{mode:0o700});
  const stat = lstatSync(path);
  if (!stat.isDirectory() || stat.uid !== process.getuid() || (stat.mode & 0o077))
    throw Error('Expected a private directory (0700)');
}

export async function copyInbox(db, home) {
  const root = join(home,'ARL-Direction');
  const ledger = join(home,'.arl-direction-delivered');
  for (const path of [root,ledger,...['cur','tmp','new'].map(d=>join(root,d))])
    privateDir(path);
  const summary = {eligible:0, added:0, existing:0, failed:0};
  await db.query('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY');
  try {
    // Serialize local invocations, including a manual run alongside a timer.
    const {rows:[lock]} = await db.query("SELECT pg_try_advisory_xact_lock(62006, 1) AS acquired");
    if (!lock.acquired) throw Error('Export already running');
    const seen = new Set(['new','cur'].flatMap(d =>
      readdirSync(join(root,d)).map(file=>file.split(':')[0])));
    const scope = 'local:' + userInfo().username;
    const {rows} = await db.query(`
      SELECT a.message_id AS id
      FROM enkyron_mail_full_messages a
      JOIN enkyron_mail_local_threads t USING(workspace_key,mailbox_key,thread_id)
      WHERE a.workspace_key=$1 AND a.mailbox_key='direction'
        AND a.direction='inbound' AND a.archive_state='body_captured'
        AND t.folder_key='inbox' ORDER BY a.message_id`,[scope]);
    summary.eligible = rows.length;
    for (const {id} of rows) {
      if (!/^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(id))
        throw Error('Invalid message ID');
      const name = id + '.arl.local';
      const marker = join(ledger,id);
      if (existsSync(marker)) { summary.existing++; continue; }
      try {
        if (!seen.has(name)) {
          const {rows:[mail]} = await db.query(`
            SELECT a.message_id AS id,a.rfc_message_id,a.sender,a.recipients,a.cc,
              a.reply_to,a.body_text_full AS body,a.body_html_inert AS html,
              m.subject,m.created_at, EXISTS (
                SELECT 1 FROM enkyron_mail_attachment_quarantine q
                WHERE q.workspace_key=a.workspace_key AND q.mailbox_key=a.mailbox_key
                  AND q.message_id=a.message_id) AS attachments
            FROM enkyron_mail_full_messages a
            JOIN enkyron_mail_local_messages m USING(workspace_key,mailbox_key,thread_id,message_id)
            WHERE a.workspace_key=$1 AND a.mailbox_key='direction'
              AND a.message_id=$2 AND a.direction='inbound'
              AND a.archive_state='body_captured'`,[scope,id]);
          if (!mail) throw Error('Missing metadata');
          const result = spawnSync('python3',['-I','-B',converter],{
            input:JSON.stringify(mail),timeout:10000,maxBuffer:16*1024*1024,
            env:{PATH:'/usr/bin:/bin'}
          });
          if (result.status!==0 || !result.stdout?.length) throw Error('Conversion failed');
          const staging = mkdtempSync(join(root,'tmp','arl-'));
          const tmp = join(staging,'mail');
          try {
            writeFileSync(tmp,result.stdout,{flag:'wx',mode:0o600,flush:true});
            linkSync(tmp,join(root,'new',name));
          } finally {
            if (existsSync(tmp)) unlinkSync(tmp);
            rmdirSync(staging);
          }
          summary.added++;
        } else summary.existing++;
        // Preserve local moves/deletions across later runs.
        writeFileSync(marker,'',{flag:'wx',mode:0o600});
      } catch { summary.failed++; }
    }
    return summary;
  } finally { await db.query('ROLLBACK'); }
}

if (process.argv[1] && resolve(process.argv[1])===fileURLToPath(import.meta.url)) {
  const {username,homedir} = userInfo();
  const db = new pg.Client({database:'arl_local',user:username,
    host:'/var/run/postgresql',port:5432,connectionTimeoutMillis:5000});
  try {
    await db.connect();
    const report = await copyInbox(db,homedir);
    console.log(join(homedir,'ARL-Direction'), report);
    if (report.failed) process.exitCode=1;
  } catch (err) {
    console.error('Direction export failed. Check local database, schema and directory permissions.',
      err.code || 'Check for another running export.');
    process.exitCode=1;
  } finally { await db.end(); }
}
