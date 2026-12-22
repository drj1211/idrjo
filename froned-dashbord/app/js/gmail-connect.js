/** Connect Gmail on the Job list: what to show, and the checks made before anything is sent. */

const EMAIL = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$/;

/** The 16 letters of a Google app password as pasted ("abcd efgh ijkl mnop"); '' when it is not one. */
export function cleanAppPassword(value) {
  const letters = String(value ?? '').replace(/\s+/g, '');
  return /^[a-z]{16}$/i.test(letters) ? letters : '';
}

export function looksLikeEmail(value) {
  const text = String(value ?? '').trim();
  return text.length <= 254 && EMAIL.test(text);
}

/** { field: 'email' | 'password', message } for what is wrong before the form is sent (the server says the same); null when it can be sent. */
export function gmailFormProblem(email, password) {
  if (!String(email ?? '').trim()) return { field: 'email', message: 'Enter your Gmail address.' };
  if (!looksLikeEmail(email)) return { field: 'email', message: 'That is not an email address. Enter your Gmail address, like name@gmail.com.' };
  if (!String(password ?? '').trim()) return { field: 'password', message: 'Paste the app password from Google.' };
  if (!cleanAppPassword(password)) return { field: 'password', message: 'A Google app password is 16 letters (Google shows them in 4 groups of 4). Copy it again.' };
  return null;
}

/**
 * Which Gmail line the Job list shows: 'connect' (the box: not set up, or Change was pressed),
 * 'retry' (the box again: Gmail refused the saved app password), 'problem' (the last check failed
 * for another reason) or 'ready'.
 */
export function gmailView(gmail = {}, editing = false) {
  if (editing || !gmail?.ready) return 'connect';
  if (gmail.login_failed) return 'retry';
  return gmail.problem ? 'problem' : 'ready';
}
