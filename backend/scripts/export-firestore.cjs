const { initializeApp, cert } = require('firebase-admin/app');
const { getFirestore } = require('firebase-admin/firestore');
const fs = require('fs');
const path = require('path');

const serviceAccount = require('C:/Users/Dell/Downloads/plms-c4067-firebase-adminsdk-fbsvc-6373fedd59.json');

initializeApp({ credential: cert(serviceAccount) });

const db = getFirestore();
const outDir = path.join(__dirname, '..', 'firestore_export');

function cleanVal(v) {
  if (v === null || v === undefined) return v;
  if (typeof v === 'object' && typeof v.toDate === 'function') return v.toDate().toISOString();
  if (v && v.seconds !== undefined && v.nanoseconds !== undefined)
    return new Date(v.seconds * 1000 + v.nanoseconds / 1e6).toISOString();
  if (Array.isArray(v)) return v.map(cleanVal);
  if (typeof v === 'object') {
    const out = {};
    for (const [k, val] of Object.entries(v)) out[k] = cleanVal(val);
    return out;
  }
  return v;
}

async function exportSubcollections(collRef) {
  const docs = await collRef.get();
  let count = docs.size;
  for (const doc of docs.docs) {
    const subcols = await doc.ref.listCollections();
    for (const sub of subcols) {
      count += await exportSubcollections(sub);
    }
  }
  return count;
}

async function main() {
  fs.mkdirSync(outDir, { recursive: true });

  console.log('Service account project:', serviceAccount.project_id);

  // Try multiple Firestore databases
  const dbIds = ['(default)', 'plms-app-e9168'];

  for (const dbId of dbIds) {
    try {
      const fdb = (dbId === '(default)') ? db : getFirestore(serviceAccount.project_id, dbId);
      const collections = await fdb.listCollections();
      if (collections.length === 0) {
        console.log(`\nDatabase "${dbId}": 0 collections`);
        continue;
      }
      console.log(`\nDatabase "${dbId}": ${collections.length} collections`);
      console.log('Collections:', collections.map(c => c.id).join(', '));

      let total = 0;
      for (const coll of collections) {
        const snap = await coll.get();
        const docs = snap.docs.map(d => ({ _id: d.id, ...cleanVal(d.data()) }));
        if (docs.length > 0) {
          fs.writeFileSync(path.join(outDir, `${coll.id}.json`), JSON.stringify(docs, null, 2));
          console.log(`  ${coll.id}: ${docs.length} documents`);
          total += docs.length;
        }
      }
      console.log(`  Total: ${total}`);
    } catch (err) {
      console.log(`\nDatabase "${dbId}": ERROR - ${err.message}`);
    }
  }

  // Also try named database from the frontend config
  try {
    const fdb = getFirestore('plms-app-e9168');
    const collections = await fdb.listCollections();
    console.log(`\nDirect project plms-app-e9168: ${collections.length} collections`);
  } catch (err) {
    console.log(`\nDirect project plms-app-e9168: ERROR - ${err.message}`);
  }
}

main().catch(err => {
  console.error('FATAL:', err.message);
  process.exit(1);
});
