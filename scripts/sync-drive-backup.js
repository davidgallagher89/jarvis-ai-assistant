const fs = require('node:fs');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const root = path.resolve(__dirname, '..');
const dataDirectory = process.env.LOCALAPPDATA
  ? path.join(process.env.LOCALAPPDATA, 'Jarvis', 'data')
  : process.platform === 'darwin'
    ? path.join(os.homedir(), 'Library', 'Application Support', 'Jarvis', 'data')
    : path.join(os.homedir(), '.local', 'share', 'jarvis', 'data');
const databasePath = path.join(dataDirectory, 'jarvis.sqlite3');
const backupPattern = /^jarvis-(\d{8})-(\d{6})\.jarvisbackup$/;

function parseBackupDate(filename) {
  const match = filename.match(backupPattern);
  if (!match) return null;
  const [, date, time] = match;
  const timestamp = new Date(
    Number(date.slice(0, 4)),
    Number(date.slice(4, 6)) - 1,
    Number(date.slice(6, 8)),
    Number(time.slice(0, 2)),
    Number(time.slice(2, 4)),
    Number(time.slice(4, 6))
  ).getTime();
  return Number.isFinite(timestamp) ? timestamp : null;
}

function findLatestBackup(directory) {
  const backups = fs.readdirSync(directory)
    .map((filename) => ({ filename, timestamp: parseBackupDate(filename) }))
    .filter((backup) => backup.timestamp !== null)
    .sort((left, right) => right.timestamp - left.timestamp);
  return backups.length
    ? { path: path.join(directory, backups[0].filename), timestamp: backups[0].timestamp }
    : null;
}

function latestDatabaseWrite(database) {
  return [`${database}`, `${database}-wal`, `${database}-shm`]
    .reduce((latest, filename) => {
      try {
        return Math.max(latest, fs.statSync(filename).mtimeMs);
      } catch (error) {
        if (error.code === 'ENOENT') return latest;
        throw error;
      }
    }, 0);
}

function shouldRestore(database, backupTimestamp) {
  return !fs.existsSync(database) || backupTimestamp > latestDatabaseWrite(database);
}

function assertServerStopped() {
  return new Promise((resolve, reject) => {
    const socket = net.createConnection({
      host: '127.0.0.1',
      port: Number(process.env.JARVIS_PORT || 8767),
    });
    socket.setTimeout(700);
    socket.once('connect', () => {
      socket.destroy();
      reject(new Error('Arresta J.A.R.V.I.S. prima di sincronizzare i dati.'));
    });
    socket.once('timeout', () => {
      socket.destroy();
      reject(new Error('Non riesco a verificare che il server locale sia spento.'));
    });
    socket.once('error', (error) => {
      if (error.code === 'ECONNREFUSED') resolve();
      else reject(error);
    });
  });
}

function runBackupCommand(mode, backupPath) {
  const result = spawnSync(
    process.execPath,
    [path.join(__dirname, 'backup-db.js'), mode, backupPath],
    { cwd: root, env: process.env, stdio: 'inherit', windowsHide: true }
  );
  if (result.error) throw result.error;
  if (result.status !== 0) {
    throw new Error(`Operazione di backup/ripristino non riuscita (codice ${result.status}).`);
  }
}

async function syncLatestBackup(directory) {
  if (!fs.existsSync(directory)) throw new Error(`Cartella backup non disponibile: ${directory}`);
  const backup = findLatestBackup(directory);
  if (!backup) {
    console.log('Nessun backup J.A.R.V.I.S. trovato su Drive; i dati locali restano invariati.');
    return;
  }
  if (!shouldRestore(databasePath, backup.timestamp)) {
    console.log('I dati locali sono piu’ recenti o uguali al backup su Drive; nessun ripristino necessario.');
    return;
  }

  await assertServerStopped();
  fs.mkdirSync(dataDirectory, { recursive: true });
  const token = `${Date.now()}-${process.pid}`;
  const stagedFiles = [`${databasePath}`, `${databasePath}-wal`, `${databasePath}-shm`]
    .filter((filename) => fs.existsSync(filename));
  const stagedDirectory = path.join(dataDirectory, `.jarvis-pre-sync-${token}`);
  const safetyDirectory = path.join(dataDirectory, 'pre-sync-backups');
  const safetyPath = path.join(safetyDirectory, `jarvis-before-sync-${token}.jarvisbackup`);
  let movedFiles = [];
  let restoreStarted = false;

  try {
    if (stagedFiles.length) {
      fs.mkdirSync(safetyDirectory, { recursive: true });
      runBackupCommand('backup', safetyPath);
      fs.mkdirSync(stagedDirectory);
      for (const filename of stagedFiles) {
        const stagedPath = path.join(stagedDirectory, path.basename(filename));
        fs.renameSync(filename, stagedPath);
        movedFiles.push({ original: filename, staged: stagedPath });
      }
    }

    restoreStarted = true;
    runBackupCommand('restore', backup.path);
    for (const file of movedFiles) fs.unlinkSync(file.staged);
    if (fs.existsSync(stagedDirectory)) fs.rmdirSync(stagedDirectory);
    console.log(`Backup cifrato ripristinato da Drive: ${path.basename(backup.path)}`);

    if (fs.existsSync(safetyDirectory)) {
      const previousSafetyBackups = fs.readdirSync(safetyDirectory, { withFileTypes: true })
        .filter((entry) => entry.isFile() && entry.name.endsWith('.jarvisbackup'))
        .map((entry) => entry.name)
        .sort()
        .reverse()
        .slice(3);
      for (const filename of previousSafetyBackups) {
        fs.unlinkSync(path.join(safetyDirectory, filename));
      }
    }
  } catch (error) {
    if (restoreStarted) {
      for (const filename of [`${databasePath}`, `${databasePath}-wal`, `${databasePath}-shm`]) {
        if (fs.existsSync(filename)) fs.unlinkSync(filename);
      }
    }
    for (const file of movedFiles.reverse()) {
      if (fs.existsSync(file.staged) && !fs.existsSync(file.original)) {
        fs.renameSync(file.staged, file.original);
      }
    }
    if (fs.existsSync(stagedDirectory)) fs.rmdirSync(stagedDirectory);
    throw error;
  }
}

async function main() {
  const directory = process.env.JARVIS_BACKUP_DIRECTORY;
  const password = process.env.JARVIS_BACKUP_PASSWORD;
  if (!directory) throw new Error('Percorso della cartella backup non configurato.');
  if (!password || password.length < 14) {
    throw new Error('Password di backup non disponibile o non valida nel Portachiavi/Windows.');
  }
  await syncLatestBackup(directory);
}

if (require.main === module) {
  main().catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
}

module.exports = {
  findLatestBackup,
  latestDatabaseWrite,
  parseBackupDate,
  shouldRestore,
};
