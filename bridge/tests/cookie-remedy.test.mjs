import test from 'node:test';
import assert from 'node:assert/strict';
import {appendCookieRemedy} from '../src/cookie-remedy.mjs';

test('only a failed typed cookie-auth outcome links to the user cookie vault', () => {
  const original = globalThis.document;
  globalThis.document = {createElement: () => ({})};
  try {
    const children = [];
    const host = {append: child => children.push(child)};
    const route = path => '/nextcloud' + path;
    for (const job of [null, {}, {status:'failed'},
      {status:'failed', failure_reason:'access_denied'},
      {status:'queued', failure_reason:'cookie_auth_required'}]) {
      appendCookieRemedy(host, job, route);
    }
    assert.equal(children.length, 0);
    appendCookieRemedy(host, {status:'failed', failure_reason:'cookie_auth_required'}, route);
    assert.equal(children.length, 1);
    assert.equal(children[0].href, '/nextcloud/settings/user/downloader#downloader-site-cookies');
    assert.equal(children[0].textContent, 'Site cookies');
  } finally {
    globalThis.document = original;
  }
});
