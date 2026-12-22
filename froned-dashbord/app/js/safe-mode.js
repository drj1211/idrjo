/** Safe mode in the dashboard: the server names what Idrjo leaves to the person. No DOM, so node tests can import it.
 *  /api/bots carries {safe_mode, safe_mode_blocked: [bot ids], safe_mode_sites: [closed site names]};
 *  /api/connections carries safe_mode_sites and its rows carry safe_mode_blocked. Only the sites in
 *  SAFE_MODE_SITES (.env) are closed; when the server names none, all six are. */

/** The six sites safe mode can keep closed, as the server names them. */
export const ALL_SITES = ['LinkedIn', 'Naukri', 'Hirist', 'Instahyre', 'Cutshort', 'Wellfound'];

/** 'LinkedIn', 'LinkedIn or Naukri', 'LinkedIn, Naukri or Hirist': all six when none are named. */
export function siteList(names) {
  const list = Array.isArray(names) && names.length ? names : ALL_SITES;
  return list.length === 1 ? list[0] : `${list.slice(0, -1).join(', ')} or ${list[list.length - 1]}`;
}

/** The Bot Crew line, naming the closed sites (data is /api/bots). */
export function safeModeLine(data) {
  const names = data?.safe_mode_sites;
  const one = Array.isArray(names) && names.length === 1;
  return `Safe mode is on. Idrjo never opens ${siteList(names)}, so ${one ? 'its bots are' : 'those bots are'} yours to do by hand.`;
}

/** The Connections line: the closed sites and Google sign-in (data is /api/connections). */
export function safeModeConnectionsLine(data) {
  const names = Array.isArray(data?.safe_mode_sites) && data.safe_mode_sites.length ? data.safe_mode_sites : ALL_SITES;
  return `Safe mode is on. Idrjo never signs in to ${siteList([...names, 'Google'])} in its own browser.`;
}

export const SAFE_MODE_REASON = 'Safe mode: you do this by hand';
export const SAFE_MODE_LINE = safeModeLine();
export const SAFE_MODE_CONNECTIONS = safeModeConnectionsLine();
/** Connection operations that open the site (disconnect clears the sign-in and then loads the site's login page); only closing a window is left. */
export const SIGN_IN_OPERATIONS = new Set(['open', 'check', 'switch', 'disconnect']);

/** Whether safe mode keeps this Bot Crew bot from starting. */
export function safeModeBlocked(bot, data) {
  return Boolean(data?.safe_mode && bot && (data.safe_mode_blocked || []).includes(bot.id));
}

/** Whether a connection operation is closed for this row. */
export function connectionBlocked(row, operation) {
  return Boolean(row?.safe_mode_blocked) && SIGN_IN_OPERATIONS.has(operation);
}

/** What a blocked connection card says instead of its sign-in status. */
export function safeModeDetail(row = {}) {
  return row.id === 'google'
    ? 'The bots never sign in to Google in their browser. Gmail is read with your app password: use Connect Gmail on the Job list page.'
    : 'Idrjo never opens ' + (row.label || row.id || 'this site') + ' while safe mode is on. Sign in and apply there yourself.';
}
