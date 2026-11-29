const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const net = require('node:net');
const {
  findLatestBackup,
  parseBackupDate,
  shouldRestore,
} = require('../scripts/sync-drive-backup');

function timestampForBackup(date) {
  const pad = (part) => String(part).padStart(2, '0');
  return `jarvis-${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}`
    + `-${pad(date.getHours())}${pad(date.getMinutes())}${pad(date.getSeconds())}.jarvisbackup`;
}

async function main() {
  assert.equal(
    parseBackupDate('jarvis-20261008-173000.jarvisbackup'),
    new Date(2026, 9, 8, 17, 30).getTime()
  );
  assert.equal(parseBackupDate('jarvis-manuale.jarvisbackup'), null);
  assert.throws(() => findLatestBackup('directory-non-esistente'));
  assert.equal(shouldRestore('database-non-esistente', Date.now()), true);

  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'jarvis-drive-sync-'));
  try {
    const backupDirectory = path.join(directory, 'drive');
    fs.mkdirSync(backupDirectory);
    fs.writeFileSync(path.join(backupDirectory, 'jarvis-20261007-173000.jarvisbackup'), 'one');
    fs.writeFileSync(path.join(backupDirectory, 'jarvis-20261008-173000.jarvisbackup'), 'two');
    assert.equal(
      path.basename(findLatestBackup(backupDirectory).path),
      'jarvis-20261008-173000.jarvisbackup'
    );

    const database = path.join(directory, 'jarvis.sqlite3');
    fs.writeFileSync(database, 'local');
    const older = new Date(2026, 9, 7, 17, 30).getTime() / 1000;
    fs.utimesSync(database, older, older);
    assert.equal(
      shouldRestore(database, parseBackupDate('jarvis-20261008-173000.jarvisbackup')),
      true
    );
    assert.equal(
      shouldRestore(database, parseBackupDate('jarvis-20261007-173000.jarvisbackup')),
      false
    );

    const sourceRoot = path.join(directory, 'source');
    const localRoot = path.join(directory, 'local');
    const sourceDatabase = path.join(sourceRoot, 'Jarvis', 'data', 'jarvis.sqlite3');
    const localDatabase = path.join(localRoot, 'Jarvis', 'data', 'jarvis.sqlite3');
    const sharedDirectory = path.join(directory, 'shared-drive');
    fs.mkdirSync(path.dirname(sourceDatabase), { recursive: true });
    fs.mkdirSync(path.dirname(localDatabase), { recursive: true });
    fs.mkdirSync(sharedDirectory);
    const python = process.platform === 'win32' ? 'python' : 'python3';
    const createDatabase = [
      'import sqlite3, sys',
      'connection = sqlite3.connect(sys.argv[1])',
      'connection.execute("CREATE TABLE state (id INTEGER PRIMARY KEY, data TEXT NOT NULL)")',
      'connection.execute("INSERT INTO state (id, data) VALUES (1, ?)", (sys.argv[2],))',
      'connection.commit()',
      'connection.close()',
    ].join('\n');
    execFileSync(python, ['-c', createDatabase, sourceDatabase, 'cloud-state']);
    execFileSync(python, ['-c', createDatabase, localDatabase, 'old-local-state']);

    const password = 'sync-test-backup-password';
    const backupName = timestampForBackup(new Date());
    execFileSync(
      process.execPath,
      [
        path.join(__dirname, '..', 'scripts', 'backup-db.js'),
        'backup',
        path.join(sharedDirectory, backupName),
      ],
      { env: { ...process.env, LOCALAPPDATA: sourceRoot, JARVIS_BACKUP_PASSWORD: password } }
    );
    const stale = new Date(2020, 0, 1);
    fs.utimesSync(localDatabase, stale, stale);

    const portProbe = net.createServer();
    const port = await new Promise((resolve, reject) => {
      portProbe.once('error', reject);
      portProbe.listen(0, '127.0.0.1', () => {
        const address = portProbe.address();
        portProbe.close((error) => error ? reject(error) : resolve(address.port));
      });
    });
    const syncEnvironment = {
      ...process.env,
      LOCALAPPDATA: localRoot,
      JARVIS_BACKUP_DIRECTORY: sharedDirectory,
      JARVIS_BACKUP_PASSWORD: password,
      JARVIS_PORT: String(port),
    };
    execFileSync(
      process.execPath,
      [path.join(__dirname, '..', 'scripts', 'sync-drive-backup.js')],
      { env: syncEnvironment }
    );
    const readState = [
      'import sqlite3, sys',
      'connection = sqlite3.connect(sys.argv[1])',
      'print(connection.execute("SELECT data FROM state WHERE id=1").fetchone()[0])',
      'connection.close()',
    ].join('\n');
    assert.equal(
      execFileSync(python, ['-c', readState, localDatabase], { encoding: 'utf8' }).trim(),
      'cloud-state'
    );
    assert.equal(
      fs.readdirSync(path.join(localRoot, 'Jarvis', 'data', 'pre-sync-backups'))
        .filter((filename) => filename.endsWith('.jarvisbackup')).length,
      1
    );

    execFileSync(python, [
      '-c',
      'import sqlite3,sys; db=sqlite3.connect(sys.argv[1]); db.execute("UPDATE state SET data=?", (sys.argv[2],)); db.commit(); db.close()',
      localDatabase,
      'new-local-state',
    ]);
    const future = new Date(Date.now() + 60_000);
    fs.utimesSync(localDatabase, future, future);
    execFileSync(
      process.execPath,
      [path.join(__dirname, '..', 'scripts', 'sync-drive-backup.js')],
      { env: syncEnvironment }
    );
    assert.equal(
      execFileSync(python, ['-c', readState, localDatabase], { encoding: 'utf8' }).trim(),
      'new-local-state'
    );
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
}

main().then(
  () => console.log('Drive backup sync selection, encrypted restore, and local-newer protection OK'),
  (error) => {
    console.error(error);
    process.exitCode = 1;
  }
);
