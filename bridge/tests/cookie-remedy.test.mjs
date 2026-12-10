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
    appendCookieRemedy(host, {status:'failed', failure_reason:'cookie_auth_required',
      url:'https://www.example.com/private?token=secret'}, route);
    assert.equal(children[1].href, '/nextcloud/settings/user/downloader?cookie_site=www.example.com#downloader-site-cookies');
    assert.ok(!children[1].href.includes('secret'));
    appendCookieRemedy(host, {status:'failed', failure_reason:'cookie_auth_required',
      url:'https://user:secret@example.com/private'}, route);
    assert.equal(children[2].href, '/nextcloud/settings/user/downloader#downloader-site-cookies');
  } finally {
    globalThis.document = original;
  }
});
