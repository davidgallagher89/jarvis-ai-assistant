const assert = require('node:assert/strict');
const { decrypt, encrypt } = require('../scripts/backup-db');

const plaintext = Buffer.from('SQLite contents: private Jarvis conversation', 'utf8');
const password = 'a-distinct-strong-backup-password';
const encrypted = encrypt(plaintext, password);

assert.notEqual(encrypted.toString('utf8'), plaintext.toString('utf8'));
assert.deepEqual(decrypt(encrypted, password), plaintext);
assert.throws(() => decrypt(encrypted, 'wrong password'), /Password errata/);

const corrupted = Buffer.from(encrypted);
corrupted[corrupted.length - 1] ^= 1;
assert.throws(() => decrypt(corrupted, password), /Password errata/);
console.log('Backup AES-GCM encryption, decryption, and tamper detection OK');
