import test from 'node:test';
import assert from 'node:assert/strict';
import { cleanAppPassword, looksLikeEmail, gmailFormProblem, gmailView } from '../app/js/gmail-connect.js';

test('an app password is its 16 letters, however Google spaced them', () => {
  assert.equal(cleanAppPassword('abcd efgh ijkl mnop'), 'abcdefghijklmnop');
  assert.equal(cleanAppPassword('  ABCDefghIJKLmnop \n'), 'ABCDefghIJKLmnop');
  for (const bad of ['abcd efgh ijkl mno', 'abcd efgh ijkl mnop q', 'abcd efgh ijkl mno1', 'my-google-password', '', null, undefined]) {
    assert.equal(cleanAppPassword(bad), '', String(bad));
  }
});

test('the form says what to fix, under the right field, before anything is sent', () => {
  assert.equal(gmailFormProblem('me@gmail.com', 'abcd efgh ijkl mnop'), null);
  assert.equal(gmailFormProblem('', 'abcd efgh ijkl mnop').field, 'email');
  assert.equal(gmailFormProblem('me@gmail', 'abcd efgh ijkl mnop').field, 'email');
  assert.equal(gmailFormProblem('me@gmail.com', '').field, 'password');
  assert.match(gmailFormProblem('me@gmail.com', 'short').message, /16 letters/);
  assert.ok(looksLikeEmail(' me.name+jobs@gmail.com '));
  assert.ok(!looksLikeEmail('me @gmail.com'));
});

test('the box shows until Gmail is connected, again when Gmail refused the saved password, and on Change', () => {
  assert.equal(gmailView({}), 'connect');
  assert.equal(gmailView({ ready: false, account: 'me@gmail.com' }), 'connect');
  assert.equal(gmailView({ ready: true, login_failed: true, problem: 'Gmail sign-in failed' }), 'retry');
  assert.equal(gmailView({ ready: true, problem: 'Could not open [Gmail]/All Mail in Gmail.' }), 'problem');
  assert.equal(gmailView({ ready: true, problem: '' }), 'ready');
  assert.equal(gmailView({ ready: true }, true), 'connect');
});
