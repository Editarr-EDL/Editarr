import { DatabaseSync } from 'node:sqlite';
import { performance } from 'node:perf_hooks';

function parameter(value) {
  if (value instanceof ArrayBuffer) return new Uint8Array(value);
  if (ArrayBuffer.isView(value)) return new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
  if (value === null || typeof value === 'string' || typeof value === 'bigint') return value;
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  throw new Error('invalid_sqlite_parameter');
}

function record(row) {
  return Object.fromEntries(Object.entries(row).map(([key, value]) => {
    if (value instanceof Uint8Array) return [key, value.slice().buffer];
    if (typeof value === 'bigint') {
      const number = Number(value);
      if (!Number.isSafeInteger(number)) throw new Error('unsafe_sqlite_integer');
      return [key, number];
    }
    return [key, value];
  }));
}

const STATEMENT_CACHE_SIZE = 256;

export class SqliteDatabase {
  constructor(path, options = {}) {
    this.connection = new DatabaseSync(path, options);
    this.connection.exec('PRAGMA foreign_keys = ON; PRAGMA busy_timeout = 5000;');
    this.statements = new Map();
  }

  /** A compiled statement for `sql`, reused across executions in a bounded least-recently-used cache. */
  compiled(sql) {
    let statement = this.statements.get(sql);
    if (statement) this.statements.delete(sql);
    else {
      statement = this.connection.prepare(sql);
      statement.setReadBigInts(true);
      if (this.statements.size >= STATEMENT_CACHE_SIZE) this.statements.delete(this.statements.keys().next().value);
    }
    this.statements.set(sql, statement);
    return statement;
  }

  prepare(sql) { return new SqliteStatement(this, sql); }

  lockWriter() {
    this.connection.exec('PRAGMA journal_mode = WAL; PRAGMA synchronous = FULL; PRAGMA locking_mode = EXCLUSIVE; BEGIN EXCLUSIVE; COMMIT;');
  }

  async batch(statements) {
    if (!statements.every(statement => statement instanceof SqliteStatement && statement.database === this)) {
      throw new Error('invalid_sqlite_batch');
    }
    this.connection.exec('BEGIN IMMEDIATE');
    try {
      const results = statements.map(statement => statement.execute());
      this.connection.exec('COMMIT');
      return results;
    } catch (error) {
      this.connection.exec('ROLLBACK');
      throw error;
    }
  }

  close() {
    this.statements.clear();
    this.connection.close();
  }
}

class SqliteStatement {
  constructor(database, sql, values = []) {
    this.database = database;
    this.sql = sql;
    this.values = values;
  }

  bind(...values) { return new SqliteStatement(this.database, this.sql, values.map(parameter)); }

  execute() {
    const started = performance.now();
    const totalChanges = this.database.compiled('SELECT total_changes() AS count');
    const before = totalChanges.get().count;
    const results = this.database.compiled(this.sql).all(...this.values).map(record);
    const changed = Number(totalChanges.get().count - before);
    const changes = changed === 0 ? 0 : Number(this.database.compiled('SELECT changes() AS count').get().count);
    return { success: true, results, meta: {
      changes, duration: performance.now() - started,
      rows_read: null, rows_written: changed,
    } };
  }

  async all() { return this.execute(); }
  async run() { return this.execute(); }
  async first(column) {
    const row = this.execute().results[0];
    if (!row) return null;
    if (column === undefined) return row;
    if (!Object.hasOwn(row, column)) throw new Error('unknown_sqlite_column');
    return row[column];
  }
}