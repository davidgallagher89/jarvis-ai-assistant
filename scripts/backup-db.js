const crypto = require('node:crypto');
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
const magic = Buffer.from('JARVISDB01\n', 'ascii');
const pythonExecutable = process.platform === 'win32' ? 'python' : 'python3';

function readSecret(prompt) {
  return new Promise((resolve, reject) => {
    if (!process.stdin.isTTY || typeof process.stdin.setRawMode !== 'function') {
      reject(new Error('Esegui questo comando in una finestra Terminale interattiva.'));
      return;
    }
    process.stdout.write(prompt);
    let value = '';
    const finish = (error) => {
      process.stdin.off('data', onData);
      process.stdin.setRawMode(false);
      process.stdin.pause();
      process.stdout.write('\n');
      if (error) reject(error);
      else resolve(value);
    };
    const onData = (chunk) => {
      for (const character of chunk.toString('utf8')) {
        if (character === '\u0003') {
          finish(new Error('Operazione annullata.'));
          return;
        }
        if (character === '\r' || character === '\n') {
          finish();
          return;
        }
        if (character === '\u0008' || character === '\u007f') {
          value = value.slice(0, -1);
          continue;
        }
        if (character >= ' ') value += character;
      }
    };
    process.stdin.setRawMode(true);
    process.stdin.resume();
    process.stdin.on('data', onData);
  });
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
      reject(new Error('Arresta J.A.R.V.I.S. prima del backup o del ripristino.'));
    });
    socket.once('timeout', () => {
      socket.destroy();
      reject(new Error('Non riesco a verificare che il server sia spento.'));
    });
    socket.once('error', (error) => {
      if (error.code === 'ECONNREFUSED') resolve();
      else reject(error);
    });
  });
}

function sqliteSnapshot() {
  const tempPath = path.join(os.tmpdir(), `jarvis-snap-${crypto.randomUUID()}.sqlite3`);
  try {
    const code = [
      'import sqlite3,sys',
      'source=sqlite3.connect(sys.argv[1])',
      'snapshot=sqlite3.connect(sys.argv[2])',
      'source.backup(snapshot)',
      'snapshot.close()',
      'source.close()',
    ].join(';');
    const result = spawnSync(pythonExecutable, ['-c', code, databasePath, tempPath], {
      windowsHide: true,
    });
    if (result.error || result.status !== 0 || !fs.existsSync(tempPath)) {
      throw new Error('Impossibile leggere un backup consistente del database locale.');
    }
    return fs.readFileSync(tempPath);
  } finally {
    if (fs.existsSync(tempPath)) fs.unlinkSync(tempPath);
  }
}

function deriveKey(password, salt) {
  return crypto.scryptSync(password, salt, 32, { N: 32768, r: 8, p: 1, maxmem: 64 * 1024 * 1024 });
}

function encrypt(database, password) {
  const salt = crypto.randomBytes(16);
  const nonce = crypto.randomBytes(12);
  const key = deriveKey(password, salt);
  try {
    const cipher = crypto.createCipheriv('aes-256-gcm', key, nonce);
    const encrypted = Buffer.concat([cipher.update(database), cipher.final()]);
    return Buffer.concat([magic, salt, nonce, cipher.getAuthTag(), encrypted]);
  } finally {
    key.fill(0);
  }
}

function decrypt(file, password) {
  const headerLength = magic.length + 16 + 12 + 16;
  if (file.length <= headerLength || !file.subarray(0, magic.length).equals(magic)) {
    throw new Error('Il file non sembra un backup J.A.R.V.I.S. valido.');
  }
  const salt = file.subarray(magic.length, magic.length + 16);
  const nonce = file.subarray(magic.length + 16, magic.length + 28);
  const tag = file.subarray(magic.length + 28, headerLength);
  const key = deriveKey(password, salt);
  try {
    const decipher = crypto.createDecipheriv('aes-256-gcm', key, nonce);
    decipher.setAuthTag(tag);
    return Buffer.concat([
      decipher.update(file.subarray(headerLength)),
      decipher.final(),
    ]);
  } catch {
    throw new Error('Password errata o file di backup danneggiato.');
  } finally {
    key.fill(0);
  }
}

function validateSqlite(database) {
  const tempPath = path.join(os.tmpdir(), `jarvis-val-${crypto.randomUUID()}.sqlite3`);
  try {
    fs.writeFileSync(tempPath, database);
    const code = [
      'import sqlite3,sys',
      'db=sqlite3.connect(sys.argv[1])',
      'db.execute("PRAGMA integrity_check").fetchone()[0]=="ok" or sys.exit(1)',
      'db.execute("SELECT data FROM state WHERE id=1").fetchone()',
    ].join(';');
    const result = spawnSync(pythonExecutable, ['-c', code, tempPath], {
      windowsHide: true,
    });
    if (result.error || result.status !== 0) {
      throw new Error('Il database nel backup non ha superato il controllo d’integrità.');
    }
  } finally {
    if (fs.existsSync(tempPath)) fs.unlinkSync(tempPath);
  }
}

async function main() {
  const [mode, target] = process.argv.slice(2);
  if (!['backup', 'restore'].includes(mode) || !target) {
    throw new Error(
      'Uso: node scripts/backup-db.js backup <percorso-file> | restore <percorso-file>'
    );
  }
  if (mode === 'backup') {
    if (!fs.existsSync(databasePath)) throw new Error('Database locale non trovato.');
    const absoluteTarget = path.resolve(target);
    if (absoluteTarget === databasePath || fs.existsSync(absoluteTarget)) {
      throw new Error('Il file di destinazione esiste gia’ o non e’ valido.');
    }
    const password = process.env.JARVIS_BACKUP_PASSWORD || await readSecret(
      'Password robusta per cifrare il backup: '
    );
    if (password.length < 14) throw new Error('Usa una password di almeno 14 caratteri.');
    if (!process.env.JARVIS_BACKUP_PASSWORD) {
      const confirmation = await readSecret('Ripeti la password del backup: ');
      if (password !== confirmation) throw new Error('Le password non coincidono.');
    }
    const encrypted = encrypt(sqliteSnapshot(), password);
    fs.mkdirSync(path.dirname(absoluteTarget), { recursive: true });
    const temporaryTarget = `${absoluteTarget}.${crypto.randomUUID()}.partial`;
    try {
      fs.writeFileSync(temporaryTarget, encrypted, { flag: 'wx' });
      fs.renameSync(temporaryTarget, absoluteTarget);
    } finally {
      if (fs.existsSync(temporaryTarget)) fs.unlinkSync(temporaryTarget);
    }
    console.log(`Backup cifrato creato: ${absoluteTarget}`);
    if (!process.env.JARVIS_BACKUP_PASSWORD) {
      console.log('Conserva la password separatamente: senza di essa non si puo’ ripristinare.');
    }
    return;
  }

  await assertServerStopped();
  const absoluteTarget = path.resolve(target);
  if (fs.existsSync(databasePath)) {
    throw new Error('Esiste gia’ un database locale. Spostalo in un backup prima del ripristino.');
  }
  const password = process.env.JARVIS_BACKUP_PASSWORD || await readSecret('Password del backup cifrato: ');
  const database = decrypt(fs.readFileSync(absoluteTarget), password);
  validateSqlite(database);
  fs.mkdirSync(path.dirname(databasePath), { recursive: true });
  const temporaryPath = path.join(path.dirname(databasePath), `jarvis-restore-${crypto.randomUUID()}.tmp`);
  try {
    fs.writeFileSync(temporaryPath, database, { flag: 'wx' });
    fs.renameSync(temporaryPath, databasePath);
  } finally {
    if (fs.existsSync(temporaryPath)) fs.unlinkSync(temporaryPath);
  }
  console.log('Database ripristinato e verificato.');
}

if (require.main === module) {
  main().catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
}

module.exports = { decrypt, encrypt, magic };
