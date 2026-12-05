const { test } = require('node:test');
const assert = require('node:assert/strict');
const { ORIGIN, httpsUrl, mailDestination } = require('../links.cjs');

test('opens only a valid same-site email link in the desktop session', () => {
  const token = 'A'.repeat(43);
  assert.equal(mailDestination(`${ORIGIN}/email/link?email-link=1#email-confirm/${token}`),
    `${ORIGIN}/?email-link=1#email-confirm/${token}`);
  assert.equal(mailDestination(`${ORIGIN}/?email-link=1#email-reset/${token}`),
    `${ORIGIN}/?email-link=1#email-reset/${token}`);
  assert.equal(mailDestination(`https://example.org/email/link?email-link=1#email-confirm/${token}`), null);
  assert.equal(mailDestination(`${ORIGIN}/?email-link=1#email-reset/invalid`), null);
  assert.equal(httpsUrl('http://example.org/'), null);
});
