const status = document.getElementById('status');
const databaseInfo = document.getElementById('databaseInfo');
const tables = document.getElementById('tables');
const profiles = document.getElementById('profiles');
const applicationData = document.getElementById('applicationData');
const refreshButton = document.getElementById('refreshButton');

function addCard(parent, heading, content) {
  const card = document.createElement('article');
  card.className = 'card';
  const title = document.createElement('h3');
  title.textContent = heading;
  const value = document.createElement('p');
  value.textContent = content;
  card.append(title, value);
  parent.append(card);
}

function renderOverview(overview) {
  databaseInfo.replaceChildren();
  tables.replaceChildren();
  profiles.replaceChildren();
  applicationData.replaceChildren();

  addCard(databaseInfo, 'File SQLite', overview.databasePath);
  addCard(databaseInfo, 'Dimensione', `${overview.databaseSizeBytes.toLocaleString('it-IT')} byte`);
  addCard(databaseInfo, 'Journal SQLite', overview.journalMode.toUpperCase());
  addCard(databaseInfo, 'Account locale', overview.account
    ? `${overview.account.email} · profilo ${overview.account.profile}`
    : 'Non configurato');

  for (const table of overview.tables) {
    const card = document.createElement('article');
    card.className = 'card table-card';
    const title = document.createElement('h3');
    title.textContent = table.name;
    const count = document.createElement('p');
    count.className = 'muted';
    count.textContent = `${table.rowCount} righe`;
    const columnList = document.createElement('ul');
    for (const column of table.columns) {
      const item = document.createElement('li');
      const constraints = [
        column.primaryKey ? 'chiave primaria' : '',
        column.notNull ? 'obbligatorio' : ''
      ].filter(Boolean);
      item.textContent = `${column.name}: ${column.type || 'JSON'}${constraints.length ? ` (${constraints.join(', ')})` : ''}`;
      columnList.append(item);
    }
    card.append(title, count, columnList);
    tables.append(card);
  }

  for (const profile of overview.profiles) {
    const item = document.createElement('li');
    item.textContent = profile;
    profiles.append(item);
  }

  for (const [section, data] of Object.entries(overview.applicationData)) {
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    const count = data && typeof data === 'object' ? Object.keys(data).length : data == null ? 0 : 1;
    summary.textContent = `${section} · ${count} elementi principali`;
    const pre = document.createElement('pre');
    pre.textContent = JSON.stringify(data, null, 2);
    details.append(summary, pre);
    applicationData.append(details);
  }
}

async function loadOverview() {
  refreshButton.disabled = true;
  status.textContent = 'Caricamento struttura e dati locali…';
  try {
    const response = await fetch('/api/database-overview', {
      credentials: 'same-origin',
      cache: 'no-store',
      headers: { Accept: 'application/json' }
    });
    const result = await response.json();
    if (response.status === 401) {
      status.textContent = 'Per vedere il database, accedi prima a J.A.R.V.I.S. e poi riapri questa pagina.';
      return;
    }
    if (!response.ok) {
      throw new Error(result.error || `Errore server: HTTP ${response.status}`);
    }
    renderOverview(result);
    status.textContent = 'Struttura e dati del database aggiornati.';
  } catch (error) {
    status.textContent = `Impossibile caricare il database: ${error.message}`;
  } finally {
    refreshButton.disabled = false;
  }
}

refreshButton.addEventListener('click', loadOverview);
loadOverview();
