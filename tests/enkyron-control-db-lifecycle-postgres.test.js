import assert from 'node:assert/strict';
import {test} from 'node:test';
import {spawnSync} from 'node:child_process';

test('canonical PostgreSQL process does not wait for 30-second idle timeout',{
  skip:!process.env.ARL_CI_POSTGRES_URL
},()=>{
  const url=new URL(process.env.ARL_CI_POSTGRES_URL);
  assert.ok(['localhost','127.0.0.1','[::1]'].includes(url.hostname));
  assert.match(url.pathname,/^\/arl_ci(?:_\w+)?$/);
  const mod=new URL('../desktop/enkyron-control-db-lifecycle.mjs',import.meta.url).href;
  const source=`
    import {openCanonicalControlDatabase,closeCanonicalControlDatabase} from ${JSON.stringify(mod)};
    const db=await openCanonicalControlDatabase();
    try {
      if(db.kind!=='postgres')throw Error('PostgreSQL required');
      if((await db.prepare('SELECT 1 AS ok').get()).ok!==1)throw Error('readback failed');
      if(db.pool.options.allowExitOnIdle!==false)throw Error('non-test pool required');
    } finally { await closeCanonicalControlDatabase(); }
    if(db.pool.totalCount!==0)throw Error('pool still holds clients');
    console.log('canonical-pool-closed');
  `;
  const result=spawnSync(process.execPath,['--input-type=module','-e',source],{
    env:{...process.env,NODE_ENV:'development',DATABASE_URL:url.href,
      DATABASE_SSL:'false',DATABASE_IDLE_TIMEOUT_MS:'30000'},
    timeout:10000,encoding:'utf8'
  });
  assert.equal(result.error,undefined,result.error?.message);
  assert.equal(result.status,0,result.stderr);
  assert.equal(result.stdout.trim(),'canonical-pool-closed');
});
