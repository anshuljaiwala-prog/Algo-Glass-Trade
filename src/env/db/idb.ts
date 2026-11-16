export type DBName = 'htf-app-db' | 'htf-historic-db' | 'htf-company-db'

function reqToPromise<T = unknown>(req: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

function txDone(tx: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve()
    tx.onerror = () => reject(tx.error)
    tx.onabort = () => reject(tx.error)
  })
}

export async function openDb(name: DBName, version: number, upgrade: (db: IDBDatabase, oldVersion: number) => void): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(name, version)
    req.onupgradeneeded = (event) => upgrade(req.result, (event as IDBVersionChangeEvent).oldVersion)
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

export async function put<T>(db: IDBDatabase, store: string, value: T, key?: IDBValidKey): Promise<void> {
  const tx = db.transaction(store, 'readwrite')
  tx.objectStore(store).put(value as any, key)
  await txDone(tx)
}

export async function getAll<T>(db: IDBDatabase, store: string): Promise<T[]> {
  const tx = db.transaction(store, 'readonly')
  const res = await reqToPromise(tx.objectStore(store).getAll())
  await txDone(tx)
  return res as T[]
}

export async function getByKey<T>(db: IDBDatabase, store: string, key: IDBValidKey): Promise<T | undefined> {
  const tx = db.transaction(store, 'readonly')
  const res = await reqToPromise(tx.objectStore(store).get(key))
  await txDone(tx)
  return res as T | undefined
}

export async function putMany<T>(db: IDBDatabase, store: string, values: T[]): Promise<void> {
  if (values.length === 0) return
  const tx = db.transaction(store, 'readwrite')
  const os = tx.objectStore(store)
  for (const v of values) os.put(v as any)
  await txDone(tx)
}

export async function clearStore(db: IDBDatabase, store: string): Promise<void> {
  const tx = db.transaction(store, 'readwrite')
  tx.objectStore(store).clear()
  await txDone(tx)
}
