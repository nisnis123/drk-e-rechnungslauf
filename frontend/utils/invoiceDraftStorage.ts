export const invoiceDraftKey = (userId: string, kind: 'incoming' | 'outgoing', invoiceId: string | null) =>
  `invoice-draft:v1:${encodeURIComponent(userId)}:${kind}:${invoiceId ?? 'new'}`;

export interface DraftAttachment { id: string; file: File }

interface StoredOriginal {
  id: string;
  name: string;
  type: string;
  lastModified: number;
  size: number;
  bytes: ArrayBuffer;
}

// WebKit can display an IndexedDB-backed File yet send an empty multipart
// request for it. Always reconstruct a memory-backed File, including for drafts
// saved by older versions. Keep the binary bytes out of localStorage.
type StoredAttachment = StoredOriginal | DraftAttachment;
export function draftAttachment(key: string, action: 'read'): Promise<DraftAttachment | undefined>;
export function draftAttachment(key: string, action: 'write', value: DraftAttachment): Promise<void>;
export function draftAttachment(key: string, action: 'delete'): Promise<void>;
export async function draftAttachment(key: string, action: 'read' | 'write' | 'delete', value?: DraftAttachment): Promise<DraftAttachment | undefined | void> {
  if (action === 'write') {
    if (!value) throw new Error('Das zu speichernde Original fehlt.');
    const { id, file } = value;
    const { name, type, lastModified, size } = file;
    const bytes = await file.arrayBuffer();
    if (!size || bytes.byteLength !== size) throw new Error('Das Original konnte nicht vollständig gelesen werden.');
    await transact(key, 'write', { id, name, type, lastModified, size, bytes });
    return;
  }
  if (action === 'delete') {
    await transact(key, 'delete');
    return;
  }
  const stored = await transact(key, 'read');
  if (!stored) return;
  const source = 'file' in stored ? stored.file : stored;
  const bytes = 'file' in stored ? await stored.file.arrayBuffer() : stored.bytes;
  if (!(bytes instanceof ArrayBuffer) || !bytes.byteLength || bytes.byteLength !== source.size) {
    throw new Error('Das gesicherte Original ist unvollständig.');
  }
  const file = new File([bytes], source.name, { type: source.type, lastModified: source.lastModified });
  return { id: stored.id, file };
}

function transact(key: string, action: 'read' | 'write' | 'delete', value?: StoredOriginal): Promise<StoredAttachment | undefined> {
  return new Promise((resolve, reject) => {
    const opening = indexedDB.open('invoice-drafts', 1);
    let failed = false;
    let transaction: IDBTransaction | undefined;
    const fail = (error: unknown) => {
      failed = true;
      clearTimeout(timer);
      reject(error);
    };
    const timer = setTimeout(() => {
      transaction?.abort();
      fail(new Error('Der lokale Dateispeicher antwortet nicht.'));
    }, 5000);
    opening.onupgradeneeded = () => opening.result.createObjectStore('originals');
    opening.onerror = () => fail(opening.error);
    opening.onblocked = () => fail(new Error('Der lokale Dateispeicher ist blockiert.'));
    opening.onsuccess = () => {
      const db = opening.result;
      if (failed) { db.close(); return; }
      try {
        transaction = db.transaction('originals', action === 'read' ? 'readonly' : 'readwrite');
        const store = transaction.objectStore('originals');
        const request = action === 'read' ? store.get(key) : action === 'delete' ? store.delete(key) : store.put(value, key);
        transaction.oncomplete = () => { clearTimeout(timer); db.close(); resolve(action === 'read' ? request.result : undefined); };
        transaction.onabort = transaction.onerror = () => { db.close(); fail(transaction?.error); };
      } catch (error) { db.close(); fail(error); }
    };
  });
}
