import { computed, nextTick, onBeforeUnmount, ref, watch, type Ref } from 'vue';
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router';
import { draftAttachment, invoiceDraftKey } from '~/utils/invoiceDraftStorage';
import { legacyInvoiceId } from '~/utils/invoiceIds';

interface DraftOptions<T> {
  kind: 'incoming' | 'outgoing';
  invoiceId: string | null;
  snapshot: () => T;
  restore: (state: T) => void;
  file?: Ref<File | null>;
}
interface StoredDraft<T> { schema: 1; state: T; attachmentId: string | null }

export function useInvoiceDraft<T extends { form: Record<string, string> }>(options: DraftOptions<T>) {
  // Freeze the owner and document for this editor. Logout must never move a draft
  // into an anonymous/another user's slot or erase it.
  const userId = useAuth().user.value?.id;
  const key = userId ? invoiceDraftKey(userId, options.kind, options.invoiceId) : null;
  const ready = ref(false), restored = ref(false), dirty = ref(false), savingFile = ref(false);
  const storageError = ref(''), fileError = ref('');
  const error = computed(() => [storageError.value, fileError.value].filter(Boolean).join(' '));
  let baseline = '', attachmentId: string | null = null;
  let active = false, finished = false, written = false;
  let fileQueue = Promise.resolve();
  let currentFile: File | null = null;
  const serialize = () => JSON.stringify(options.snapshot());

  async function readDraft(key: string) {
    const storage = window.localStorage;
    const current = storage.getItem(key);
    if (current || !userId || !options.invoiceId) return current;

    const prefix = invoiceDraftKey(userId, options.kind, '');
    for (let index = 0; index < storage.length; index++) {
      const oldKey = storage.key(index);
      if (!oldKey?.startsWith(prefix)) continue;
      if (await legacyInvoiceId('invoice', oldKey.slice(prefix.length)) !== options.invoiceId) continue;
      const raw = storage.getItem(oldKey);
      if (!raw) continue;
      const attachment = options.file ? await draftAttachment(oldKey, 'read') : undefined;
      const existing = storage.getItem(key);
      if (existing) return existing;
      if (attachment) await draftAttachment(key, 'write', attachment);
      storage.setItem(key, raw);
      storage.removeItem(oldKey);
      if (attachment) await draftAttachment(oldKey, 'delete');
      return raw;
    }
    return null;
  }

  function persist() {
    if (!active || finished) return;
    const state = serialize();
    dirty.value = restored.value || state !== baseline || !!options.file?.value;
    try {
      if (!key) throw new Error('Kein Benutzer');
      if (!dirty.value) {
        if (written) window.localStorage.removeItem(key);
        written = false;
        return;
      }
      const draft: StoredDraft<T> = { schema: 1, state: JSON.parse(state), attachmentId };
      window.localStorage.setItem(key, JSON.stringify(draft));
      written = true;
      storageError.value = '';
    } catch {
      storageError.value = 'Der Entwurf konnte nicht lokal gespeichert werden. Bitte Browser-Speicher freigeben oder erlauben und diesen Tab geöffnet lassen.';
    }
  }

  function storeFile(file: File | null) {
    if (!active || finished || file === currentFile) return;
    currentFile = file;
    attachmentId = file ? crypto.randomUUID() : null;
    const id = attachmentId;
    savingFile.value = true;
    persist();
    fileQueue = fileQueue.then(async () => {
      try {
        if (!key) throw new Error('Kein Benutzer');
        if (file && id) await draftAttachment(key, 'write', { id, file });
        else await draftAttachment(key, 'delete');
        if (id === attachmentId) fileError.value = '';
      } catch {
        if (id === attachmentId) fileError.value = 'Das Rechnungsoriginal konnte nicht lokal gesichert werden. Bitte diesen Tab geöffnet lassen und Browser-Speicher freigeben oder erlauben.';
      } finally {
        if (id === attachmentId) savingFile.value = false;
      }
    });
  }

  // Synchronous text writes also cover an immediate swipe/reload after typing.
  watch(options.snapshot, persist, { deep: true, flush: 'sync' });
  if (options.file) watch(options.file, storeFile, { flush: 'sync' });

  async function restore() {
    baseline = serialize();
    try {
      if (!key) throw new Error('Kein Benutzer');
      const raw = await readDraft(key);
      if (!raw) return false;
      const draft = JSON.parse(raw) as StoredDraft<T>;
      const form = draft.state?.form;
      // Older outgoing drafts used v-model on a number input for the discount period.
      if (options.kind === 'outgoing' && typeof form?.skonto_tage === 'number') {
        form.skonto_tage = String(form.skonto_tage);
      }
      if (draft.schema !== 1 || !form || typeof form !== 'object'
        || Object.values(form).some(value => typeof value !== 'string')) throw new Error('Ungültiger Entwurf');
      options.restore(draft.state);
      restored.value = true;
      attachmentId = draft.attachmentId;
      if (options.file && attachmentId) {
        try {
          const attachment = await draftAttachment(key, 'read');
          if (!attachment || attachment.id !== attachmentId || !(attachment.file instanceof File)) throw new Error('Original fehlt');
          options.file.value = attachment.file;
          currentFile = attachment.file;
        } catch {
          fileError.value = 'Die Eingaben wurden wiederhergestellt, das lokale Rechnungsoriginal ist jedoch nicht verfügbar. Bitte dieselbe Datei erneut auswählen.';
        }
      }
      await nextTick();
      active = true;
      ready.value = true;
      dirty.value = true;
      return true;
    } catch {
      storageError.value = 'Der lokale Entwurf konnte nicht gelesen werden. Bitte die Browser-Speichereinstellungen prüfen.';
      return false;
    }
  }

  async function start() {
    if (active || finished) return;
    await nextTick();
    baseline = serialize();
    active = true;
    ready.value = true;
  }

  async function complete() {
    // Stop writers before deletion so late requests/unmount cannot recreate a
    // draft after the server has accepted the invoice.
    finished = true;
    active = false;
    dirty.value = false;
    restored.value = false;
    await fileQueue;
    try {
      if (key) {
        window.localStorage.removeItem(key);
        if (options.file) await draftAttachment(key, 'delete');
      }
    } catch {
      storageError.value = 'Der lokale Entwurf konnte nicht entfernt werden.';
    }
  }

  async function discard() {
    if (!window.confirm('Diesen lokalen Entwurf mit allen Eingaben und dem gesicherten Original endgültig verwerfen?')) return false;
    await complete();
    return true;
  }

  async function canLeave() {
    persist();
    if (!dirty.value) return true;
    const message = error.value
      ? 'Die Rechnung ist noch nicht gespeichert und der lokale Entwurf ist nicht vollständig gesichert. Trotzdem verlassen?'
      : 'Die Rechnung ist noch nicht gespeichert. Seite verlassen und später mit dem lokalen Entwurf fortfahren?';
    if (!window.confirm(message)) return false;
    const previousError = error.value;
    await fileQueue;
    if (error.value && error.value !== previousError) return window.confirm('Das Rechnungsoriginal konnte nicht lokal gesichert werden. Trotzdem verlassen?');
    return true;
  }
  function beforeUnload(event: BeforeUnloadEvent) {
    persist();
    if (!dirty.value) return;
    event.preventDefault();
    event.returnValue = '';
  }
  onBeforeRouteLeave(canLeave);
  onBeforeRouteUpdate((to, from) => to.path === from.path && JSON.stringify(to.query) === JSON.stringify(from.query) ? true : canLeave());
  watch(dirty, value => {
    if (value) window.addEventListener('beforeunload', beforeUnload);
    else window.removeEventListener('beforeunload', beforeUnload);
  }, { flush: 'sync' });
  window.addEventListener('pagehide', persist);
  window.document.addEventListener('visibilitychange', persist);
  onBeforeUnmount(() => {
    persist();
    active = false;
    window.removeEventListener('beforeunload', beforeUnload);
    window.removeEventListener('pagehide', persist);
    window.document.removeEventListener('visibilitychange', persist);
  });
  return { ready, restored, dirty, savingFile, error, restore, start, complete, discard };
}
