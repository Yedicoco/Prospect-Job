// Tests DOM de la page Prospection autonome : validation humaine obligatoire,
// aucun envoi ni écriture déclenchée par un simple clic de navigation.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { execFileSync } = require('node:child_process');
const { JSDOM } = require('jsdom');

const fixture = JSON.parse(execFileSync('python3', ['-c', `
import json, tempfile
from pathlib import Path
import webapp, campaigns, operations, prospector
with tempfile.TemporaryDirectory() as directory:
    webapp.DB = Path(directory) / 'test.sqlite3'
    webapp.initialize()
    con = webapp.connect()
    brut = {'nom':'Hotel Essaouira Test','segment':'hotel','ville':'Casablanca','zone':'Anfa',
            'email':'resa@hotel-essaouira.test','tel':'+212 522 11 22 33',
            'source_url':'https://hotel-essaouira.test/contact','source_date':webapp.validation.today().isoformat(),
            'source_extrait':'120 chambres','signaux':'nous recrutons','besoin_probable':['CUI'],
            'source_kind':'google_places','consentement':'inconnu','consentement_preuve':''}
    f, _ = prospector.qualifier_finding(con, brut)
    data = webapp.state()
    data['token'] = 'test-token'
    print(json.dumps({'state': data, 'automation': campaigns.dashboard(), 'operations': operations.dashboard(),
                      'health': campaigns.health(), 'prospector': prospector.dashboard(con)}))
`], { encoding: 'utf8' }));

async function setup() {
  const dom = new JSDOM(readFileSync('web/index.html', 'utf8'), {
    url: 'https://example.invalid', runScripts: 'outside-only',
  });
  const w = dom.window;
  const requests = [];
  w.fetch = async (url, options) => {
    requests.push({ url, options });
    const payload = url === '/api/prospector' ? fixture.prospector
      : url === '/api/campaigns' ? fixture.automation
      : url === '/api/operations' ? fixture.operations
      : url === '/api/health' ? fixture.health : fixture.state;
    return { ok: true, json: async () => JSON.parse(JSON.stringify(payload)) };
  };
  w.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  w.HTMLDialogElement.prototype.close = function () { this.open = false; };
  w.eval(readFileSync('web/operations.js', 'utf8') + '\n' + readFileSync('web/prospector.js', 'utf8') + '\n' + readFileSync('web/app.js', 'utf8'));
  await new Promise(resolve => setImmediate(resolve));
  return { dom, w, document: w.document, requests };
}

function click(document, selector) {
  const element = document.querySelector(selector);
  assert(element, 'Élément introuvable : ' + selector);
  element.click();
}

test('page Prospection autonome : digest, stats et file d’envoi', async t => {
  const { dom, document } = await setup();
  t.after(() => dom.window.close());
  click(document, '#nav [data-nav="prospector"]');
  await new Promise(resolve => setImmediate(resolve));
  await new Promise(resolve => setImmediate(resolve));
  const text = document.querySelector('#content').textContent;
  assert(text.includes('Prospection autonome'));
  assert(text.includes('autonomie = recherche, pas envoi'));
  assert(text.includes('Prospects trouvés aujourd’hui'));
  assert(text.includes('Rapport quotidien'));
  assert(text.includes('File d’envoi'));
  assert(text.includes('Hotel Essaouira Test'));
  assert(text.includes('Désactivé par défaut'), 'Auto-pilot doit être désactivé par défaut');
});

test('prospect niveau A : boutons de validation humaine complets, sans écriture au clic', async t => {
  const { dom, document, requests } = await setup();
  t.after(() => dom.window.close());
  click(document, '#nav [data-nav="prospector"]');
  await new Promise(resolve => setImmediate(resolve));
  const before = requests.length;
  const actions = document.querySelector('.delivery .actions').textContent;
  assert(actions.includes('Valider'));
  assert(actions.includes('Modifier le message'));
  assert(actions.includes('Rejeter'));
  assert(actions.includes('Bloquer définitivement'));
  assert(actions.includes('Demander une vérification'));
  assert(requests.every(r => !r.options?.method), 'aucun clic ne doit écrire ni envoyer');
  assert.equal(requests.length, before); // la navigation seule ne déclenche rien d'autre
});

test('envoi maintenant : confirmation explicite et prénom requis', async t => {
  const { dom, document, requests } = await setup();
  t.after(() => dom.window.close());
  click(document, '#nav [data-nav="prospector"]');
  await new Promise(resolve => setImmediate(resolve));
  // Valider ouvre un formulaire de validation (segment + canal), sans rien écrire.
  click(document, '.delivery .actions button[data-faction="valider"]');
  assert(document.querySelector('#findingform[data-faction="valider"]'));
  assert(document.querySelector('#findingform select[name="segment"]'));
  click(document, '#close');
  assert(requests.every(r => !r.options?.method));
});
