import test from 'node:test';
import assert from 'node:assert/strict';
import { siteList, safeModeLine, safeModeConnectionsLine, SAFE_MODE_LINE, SAFE_MODE_CONNECTIONS } from '../app/js/safe-mode.js';

test('safe mode names only the sites the server says are closed', () => {
  assert.equal(siteList(['LinkedIn']), 'LinkedIn');
  assert.equal(siteList(['LinkedIn', 'Naukri']), 'LinkedIn or Naukri');
  assert.equal(siteList([]), 'LinkedIn, Naukri, Hirist, Instahyre, Cutshort or Wellfound');
  assert.equal(safeModeLine({ safe_mode: true, safe_mode_sites: ['LinkedIn'] }),
    'Safe mode is on. Idrjo never opens LinkedIn, so its bots are yours to do by hand.');
  assert.equal(safeModeConnectionsLine({ safe_mode_sites: ['LinkedIn'] }),
    'Safe mode is on. Idrjo never signs in to LinkedIn or Google in its own browser.');
});

test('without a list from the server all six stay named', () => {
  assert.equal(SAFE_MODE_LINE, 'Safe mode is on. Idrjo never opens LinkedIn, Naukri, Hirist, Instahyre, Cutshort or Wellfound, so those bots are yours to do by hand.');
  assert.equal(SAFE_MODE_CONNECTIONS, 'Safe mode is on. Idrjo never signs in to LinkedIn, Naukri, Hirist, Instahyre, Cutshort, Wellfound or Google in its own browser.');
});
