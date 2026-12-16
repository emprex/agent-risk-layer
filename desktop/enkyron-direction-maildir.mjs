// Direct Resend Inbox → local Maildir. PostgreSQL supplies the operator grant only.
import {mailAccess} from './enkyron-mail-service.mjs';
import {loadPrivateResendConfig} from './enkyron-mail-private-config.mjs';
import {createResendInboxReader} from './enkyron-resend-inbox-read.mjs';
import {setTimeout as sleep} from 'node:timers/promises';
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

async function* pages(getPage) {
  const cursors = new Set();
  let after = null;
  do {
    const page = await getPage(after);
    yield* page.items;
    if (!page.has_more) return;
    after = page.items.at(-1)?.id;
    if (!after || cursors.has(after)) throw Error('Invalid Resend pagination');
    cursors.add(after);
  } while (true);
}

async function pacedFetch(url, options) {
  await sleep(600);
  const response = await fetch(url, options);
  if (response.status !== 429) return response;
  await response.body?.cancel();
  const seconds = Number(response.headers.get('retry-after') || 2);
  if (!(seconds >= 0 && seconds <= 5)) return response;
  await sleep(Math.max(seconds,1)*1000);
  return fetch(url,options);
}

export async function copyInbox(db, home, config=loadPrivateResendConfig, transport=pacedFetch) {
  const operator = userInfo().username;
  const mailbox = 'direction';
  const access = await mailAccess(db,operator);
  const granted = access.mailboxes.some(item=>item.key===mailbox && item.can_read);
  if (!granted) throw Error('Direction read permission unavailable');
  const reader = createResendInboxReader({
    ...await config(), organizationId:'local-workspace:'+operator,
    authoriseRead:key=>granted && key===mailbox, fetchImpl:transport
  });
  const root = join(home,'ARL-Direction');
  const ledger = join(home,'.arl-direction-delivered');
  for (const path of [root,ledger,...['cur','tmp','new'].map(d=>join(root,d))])
    privateDir(path);
  const summary = {eligible:0, added:0, existing:0, failed:0};
  const seen = new Set(['new','cur'].flatMap(d =>
    readdirSync(join(root,d)).map(file=>file.split(':')[0])));
  const threads = pages(after=>reader.listThreads({mailbox,folder:'inbox',limit:50,after}));
  for await (const thread of threads) {
    const threadId = thread.id;
    const messages = pages(after=>reader.listThreadEmails({mailbox,threadId,limit:50,after}));
    for await (const item of messages) {
      if (item.direction !== 'inbound') continue;
      const id = item.id;
      summary.eligible++;
      if (!/^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(id))
        throw Error('Invalid message ID');
      const name = id + '.arl.local';
      const marker = join(ledger,id);
      if (existsSync(marker)) { summary.existing++; continue; }
      try {
        if (!seen.has(name)) {
          const detail = await reader.getThreadEmail({mailbox,threadId,emailId:id});
          if (detail.direction !== 'inbound' || detail.id !== id ||
              (detail.text == null && detail.html == null && !detail.attachments.length))
            throw Error('Missing inbound message');
          const mail = {
            id, subject:item.subject || thread.subject, created_at:item.created_at,
            sender:detail.from || item.from, recipients:detail.to, cc:detail.cc,
            reply_to:detail.reply_to, rfc_message_id:detail.rfc_message_id,
            body:detail.text ?? null, html:detail.html ?? null,
            attachments:detail.attachments.length > 0
          };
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
      } catch (error) {
        if (/HTTP (401|403|429)/.test(error.message)) throw error;
        summary.failed++;
      }
    }
  }
  return summary;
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
    console.error('Direction sync failed. Check Resend, local read grant and private directories.',
      err.message?.match(/HTTP [0-9]{3}/)?.[0] || err.code || '');
    process.exitCode=1;
  } finally { await db.end(); }
}
