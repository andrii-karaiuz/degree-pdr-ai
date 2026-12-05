const ORIGIN = 'https://pdr.karaiuz.app';

function httpsUrl(value) {
  try {
    const url = new URL(value);
    if (url.protocol === 'https:' && !url.username && !url.password) return url;
  } catch { /* An invalid URL is not opened. */ }
  return null;
}

function mailDestination(value) {
  if (value.length > 256) return null;
  const url = httpsUrl(value.trim());
  if (!url || url.origin !== ORIGIN || (url.pathname !== '/email/link' && url.pathname !== '/') ||
      url.search !== '?email-link=1' || !/^#email-(confirm|reset)\/[A-Za-z0-9_-]{43}$/.test(url.hash)) return null;
  return `${ORIGIN}/?email-link=1${url.hash}`;
}

module.exports = { ORIGIN, httpsUrl, mailDestination };
