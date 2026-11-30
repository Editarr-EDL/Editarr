import { lstatSync } from 'node:fs';
import { isAbsolute, join } from 'node:path';
import { databaseFingerprint, openDatabase, upgradeOpenDatabase } from './schema.mjs';

/** Open the runtime writer, upgrading a supported store before returning the same connection. */
export async function openStartupDatabase(path, { backupRoot, root } = {}) {
  const store = openDatabase(path, root, true);
  const { database, inventory, version } = store;
  if (version === inventory.length) return database;
  try {
    if (!backupRoot || !isAbsolute(backupRoot) || !lstatSync(backupRoot, { throwIfNoEntry: false })?.isDirectory()) {
      throw new Error('upgrade_backup_root_unavailable');
    }
    const sourceFingerprint = databaseFingerprint(database);
    const name = `pre-upgrade-v${version}-to-v${inventory.length}-${sourceFingerprint}.sqlite`;
    console.log(`community_upgrade_started snapshot=${name}`);
    await upgradeOpenDatabase(store, join(backupRoot, name), { sourceFingerprint });
    console.log(`community_upgrade_complete snapshot=${name}`);
    return database;
  } catch (error) {
    database.close();
    if (error.message === 'upgrade_backup_root_unavailable' || error.message === 'upgrade_backup_failed') throw error;
    throw new Error('database_upgrade_failed', { cause: error });
  }
}
