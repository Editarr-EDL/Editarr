import assert from 'node:assert/strict';
import { test } from 'node:test';
import { cpSync, mkdirSync, mkdtempSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { DatabaseSync } from 'node:sqlite';
import { initializeDatabase, migrationsDirectory, openDatabase, verifySnapshot } from '../../src/runtime/schema.mjs';
import { openStartupDatabase } from '../../src/runtime/startup-database.mjs';

function fixture(t) {
  const directory = mkdtempSync(join(tmpdir(), 'community-startup-'));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  const path = join(directory, 'community.sqlite');
  const backupRoot = join(directory, 'backups');
  const original = join(directory, 'original');
  mkdirSync(backupRoot);
  mkdirSync(original);
  cpSync(new URL('0001_master_baseline.sql', migrationsDirectory), join(original, '0001_master_baseline.sql'));
  const originalRoot = pathToFileURL(`${original}/`);
  initializeDatabase(path, originalRoot);
  const { database } = openDatabase(path, originalRoot);
  try {
    database.connection.exec(`INSERT INTO contributors (contributor_id, discord_user_id, display_name, display_name_key, created_at)
      VALUES ('test', '12345678901234567', 'Operator Test', 'operator test', 1);
      INSERT INTO installations VALUES ('installation', 'test', 1);
      INSERT INTO installation_keys VALUES ('key', 'installation', 'Ed25519', X'00FF0180', 'active', 1, NULL);`);
  } finally { database.close(); }
  return { directory, path, backupRoot, original, originalRoot };
}

function key(db) {
  return db.prepare('SELECT public_key FROM installation_keys WHERE key_id = ?').get('key').public_key;
}

test('startup backs up a populated supported store, migrates it, and retains the writer lock', async t => {
  const { path, backupRoot } = fixture(t);
  const database = await openStartupDatabase(path, { backupRoot });
  const snapshots = readdirSync(backupRoot);
  try {
    assert.equal(snapshots.length, 1);
    assert.match(snapshots[0], /^pre-upgrade-v1-to-v\d+-[\da-f]{64}\.sqlite$/);
    const pathToSnapshot = join(backupRoot, snapshots[0]);
    assert.equal(statSync(pathToSnapshot).mode & 0o777, 0o600);
    const { version, current } = verifySnapshot(pathToSnapshot);
    assert.equal(version, 1);
    assert.equal(database.connection.prepare('PRAGMA user_version').get().user_version, current);
    assert.deepEqual(key(database.connection), new Uint8Array([0, 255, 1, 128]));
    const snapshot = new DatabaseSync(pathToSnapshot, { readOnly: true });
    try { assert.deepEqual(key(snapshot), key(database.connection)); }
    finally { snapshot.close(); }
    const other = new DatabaseSync(path);
    try { assert.throws(() => other.exec('BEGIN IMMEDIATE'), /locked/); }
    finally { other.close(); }
  } finally { database.close(); }
  (await openStartupDatabase(path)).close();
  assert.deepEqual(readdirSync(backupRoot), snapshots);
});

test('startup refuses an upgrade without a backup destination and releases the lock', async t => {
  const { path, backupRoot, originalRoot } = fixture(t);
  await assert.rejects(openStartupDatabase(path), /upgrade_backup_root_unavailable/);
  const { database, version } = openDatabase(path, originalRoot);
  try {
    assert.equal(version, 1);
    assert.deepEqual(key(database.connection), new Uint8Array([0, 255, 1, 128]));
  } finally { database.close(); }
  assert.deepEqual(readdirSync(backupRoot), []);
});

test('failed startup migration rolls back and reuses its verified backup only for unchanged data', async t => {
  const { path, backupRoot, directory, original, originalRoot } = fixture(t);
  const next = join(directory, 'next');
  cpSync(original, next, { recursive: true });
  writeFileSync(join(next, '0002_unupgradable.sql'),
    "CREATE UNIQUE INDEX unique_installation_key ON installation_keys(created_at); INSERT INTO contributors (contributor_id) VALUES ('invalid');");
  const options = { backupRoot, root: pathToFileURL(`${next}/`) };
  await assert.rejects(openStartupDatabase(path, options), /database_upgrade_failed/);
  const snapshots = readdirSync(backupRoot);
  assert.equal(snapshots.length, 1);
  assert.equal(verifySnapshot(join(backupRoot, snapshots[0]), { root: originalRoot }).version, 1);
  await assert.rejects(openStartupDatabase(path, options), /database_upgrade_failed/);
  assert.deepEqual(readdirSync(backupRoot), snapshots);
  const snapshotPath = join(backupRoot, snapshots[0]);
  const walSnapshot = new DatabaseSync(snapshotPath);
  try { walSnapshot.exec('PRAGMA journal_mode = WAL;'); }
  finally { walSnapshot.close(); }
  await assert.rejects(openStartupDatabase(path, options),
    error => error.message === 'upgrade_backup_failed' && error.cause?.message === 'backup_not_standalone');
  const altered = new DatabaseSync(snapshotPath);
  try {
    altered.exec("PRAGMA journal_mode = DELETE; UPDATE contributors SET display_name = 'Altered Backup' WHERE contributor_id = 'test'");
  } finally { altered.close(); }
  await assert.rejects(openStartupDatabase(path, options),
    error => error.message === 'upgrade_backup_failed' && error.cause?.message === 'backup_inventory_mismatch');
  const { database, version } = openDatabase(path, originalRoot);
  try {
    assert.equal(version, 1);
    assert.deepEqual(key(database.connection), new Uint8Array([0, 255, 1, 128]));
    assert.equal(database.connection.prepare("SELECT display_name FROM contributors WHERE contributor_id = 'test'").get().display_name, 'Operator Test');
    database.connection.exec("UPDATE contributors SET display_name = 'Updated Name' WHERE contributor_id = 'test'");
  } finally { database.close(); }
  await assert.rejects(openStartupDatabase(path, options), /database_upgrade_failed/);
  const changedSnapshots = readdirSync(backupRoot).filter(name => !snapshots.includes(name));
  assert.equal(changedSnapshots.length, 1);
  const snapshot = new DatabaseSync(join(backupRoot, changedSnapshots[0]), { readOnly: true });
  try {
    assert.equal(snapshot.prepare("SELECT display_name FROM contributors WHERE contributor_id = 'test'").get().display_name, 'Updated Name');
  } finally { snapshot.close(); }
});
