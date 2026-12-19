// One-command ENKYRON subprocess lifecycle; not used to close the ARL server.
export function createCanonicalControlDatabaseLifecycle(load=async()=>{
  const {db}=await import('../src/db.js');
  return db;
}){
  let opened=null,closing=null,closed=false;
  return {
    async open(){
      if(closed)throw new Error('Control review: canonical bridge database already closed');
      if(!opened)opened=Promise.resolve().then(load);
      return opened;
    },
    async close(){
      if(closing)return closing;
      closed=true;
      if(!opened)return;
      closing=(async()=>{
        let db;
        try { db=await opened; } catch { return; }
        await db.close();
      })();
      return closing;
    }
  };
}
const lifecycle=createCanonicalControlDatabaseLifecycle();
export const openCanonicalControlDatabase=()=>lifecycle.open();
export const closeCanonicalControlDatabase=()=>lifecycle.close();
