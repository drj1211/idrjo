import { h } from '../dom.js';
import { icon } from '../icons.js';
import { api } from '../api.js';
import { S, form } from '../state.js';
import { navigate } from '../router.js';
import { quickButton, field } from '../forms.js';
import { panel, empty, errorState, loadingState } from '../components/panel.js';
import { confirmDialog } from '../components/dialog.js';
import { toast } from '../components/toast.js';
import { segmented } from '../components/segmented.js';
import { num } from '../format.js';
import { siteList } from '../safe-mode.js';
import { JOB_TABS as TABS, safeHref, scoreBand, jobBrief, visibleJobs, jobOrigin, boardsSummary } from '../job-list.js';
import { cleanAppPassword, gmailFormProblem, gmailView } from '../gmail-connect.js';

/** Job list: openings from job-alert emails, read over IMAP. The person applies on the site and marks it here. */
const PAGE = 50;

function stamp(iso) {
  const date = new Date(iso || '');
  return iso && Number.isFinite(date.getTime())
    ? date.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '';
}

export function tailorFor(job) {
  Object.assign(form('resume'), { jd_text: jobBrief(job), title: job.title || '', company: job.company || '' });
  navigate('resume');
}

export function explainJobsError(error) {
  if (error?.status === 404) return 'The dashboard server is running older code and has no job list yet. Restart the dashboard and reload this page.';
  return error?.message || 'The job list could not be loaded.';
}

/** The Connect Gmail box. Made once per page, so a refresh never clears what is being typed. */
function connectGmailBox({ onConnected, onCancel }) {
  const title = h('strong', { class: 'jobs-gmail-title' });
  const intro = h('p', { class: 'jobs-gmail-intro' });
  const email = h('input', { class: 'input', type: 'email', name: 'email', autocomplete: 'email', spellcheck: 'false', autocapitalize: 'off', placeholder: 'name@gmail.com' });
  const password = h('input', { class: 'input', type: 'password', name: 'app_password', autocomplete: 'new-password', spellcheck: 'false', autocapitalize: 'off', autocorrect: 'off', placeholder: '16 letters', maxlength: '32' });
  const emailField = field('Gmail address', email);
  const passwordField = field('App password', password);
  const error = h('p', { class: 'field-error jobs-gmail-error', role: 'alert', hidden: true });
  const submit = h('button', { class: 'btn btn-primary', type: 'submit' }, 'Connect');
  const cancel = h('button', { class: 'btn', type: 'button', onclick: () => onCancel() }, 'Cancel');
  const say = message => { error.textContent = message || ''; error.hidden = !message; };
  email.addEventListener('input', () => { emailField.clearError(); say(''); });
  password.addEventListener('input', () => { passwordField.clearError(); say(''); });
  let busy = false;
  async function connect(event) {
    event.preventDefault();
    if (busy) return;
    const problem = gmailFormProblem(email.value, password.value);
    if (problem) {
      const wrong = problem.field === 'email' ? emailField : passwordField;
      wrong.setError(problem.message); wrong.controlElement.focus();
      return;
    }
    busy = true; submit.disabled = true; submit.textContent = 'Checking with Gmail…'; say('');
    try {
      const reply = await api('/api/jobs/gmail', { email: email.value.trim(), app_password: cleanAppPassword(password.value) });
      password.value = '';
      await onConnected(reply);
    } catch (failure) {
      if (failure.name !== 'AbortError') say(failure.message || 'Gmail could not be connected. Try again.');
    } finally {
      busy = false; submit.disabled = false; submit.textContent = 'Connect';
    }
  }
  const element = h('form', { class: 'jobs-gmail', novalidate: 'novalidate', 'aria-label': 'Connect Gmail', onsubmit: connect },
    title, intro,
    h('div', { class: 'jobs-gmail-fields' }, emailField, passwordField),
    h('p', { class: 'jobs-gmail-hint small muted' }, 'Make an app password at ',
      h('a', { href: 'https://myaccount.google.com/apppasswords', target: '_blank', rel: 'noopener noreferrer', text: 'myaccount.google.com/apppasswords' }),
      ' (it needs 2-Step Verification). It is saved only in this computer’s .env file.'),
    error,
    h('div', { class: 'jobs-gmail-actions' }, submit, cancel));
  return {
    show(mode, gmail = {}) {
      element.dataset.mode = mode;
      title.textContent = mode === 'retry' ? 'Gmail did not accept the saved app password.' : 'Connect Gmail';
      intro.textContent = mode === 'retry'
        ? 'Make a new app password and connect again. Until then no job alerts can be read.'
        : 'Idrjo reads your job-alert emails with a Gmail app password, not your Google password.';
      if (!email.value && gmail.account) email.value = gmail.account;
      cancel.hidden = !(gmail.ready && mode === 'connect');
      return element;
    },
    focus() { (email.value ? password : email).focus(); },
  };
}

function gmailNotice(data, box, editing, change) {
  const gmail = data?.gmail || {};
  const view = gmailView(gmail, editing);
  if (view === 'connect' || view === 'retry') return box.show(view, gmail);
  const again = h('button', { class: 'btn btn-sm jobs-gmail-change', type: 'button', onclick: change }, 'Change');
  if (view === 'problem') return h('div', { class: 'inline-notice jobs-setup', role: 'status' },
    h('strong', { text: 'The last check did not work.' }), ' ', h('span', { text: gmail.problem }), ' ', again);
  return h('p', { class: 'jobs-mail small muted' }, icon('check', 'icon icon-sm'), `Reading ${gmail.account || 'your Gmail'} with an app password. Nothing is sent.`, again);
}

function chips(values, cls) {
  return values?.length ? h('ul', { class: `jobs-chips ${cls}` }, values.map(value => h('li', { text: value }))) : null;
}

function jobCard(job, act) {
  const href = safeHref(job.url);
  const extra = (job.links || []).map(safeHref).filter(link => link && link !== href);
  const band = scoreBand(job.score);
  const meta = [job.location, job.experience, job.salary, job.posted].filter(Boolean);
  const buttons = [];
  if (href) buttons.push(h('a', { class: 'btn btn-sm', href, target: '_blank', rel: 'noopener noreferrer', 'aria-label': `Open job: ${job.title || 'job'}` }, 'Open job', icon('arrow-up-right', 'icon icon-sm')));
  if (job.state !== 'skipped') buttons.push(h('button', { class: 'btn btn-sm', type: 'button', onclick: () => tailorFor(job) }, icon('file', 'icon icon-sm'), 'Tailor resume'));
  if (job.state === 'new') {
    buttons.push(h('button', { class: 'btn btn-sm btn-primary', type: 'button', onclick: event => act(job, 'applied', event.currentTarget) }, icon('check', 'icon icon-sm'), 'I applied'));
    buttons.push(h('button', { class: 'btn btn-sm', type: 'button', onclick: event => act(job, 'skipped', event.currentTarget) }, 'Not for me'));
  } else if (job.state === 'skipped') {
    buttons.push(h('button', { class: 'btn btn-sm', type: 'button', onclick: event => act(job, 'new', event.currentTarget) }, icon('refresh', 'icon icon-sm'), 'Restore'));
  }
  const source = [jobOrigin(job), stamp(job.mail?.date || job.first_seen)].filter(Boolean).join(' · ');
  return h('article', { class: 'job-card', dataset: { jobId: job.id, state: job.state || 'new', band: band || 'none' } },
    h('div', { class: 'job-head' },
      h('div', { class: 'job-identity' },
        h('h3', { class: 'job-title' }, href
          ? h('a', { href, target: '_blank', rel: 'noopener noreferrer', class: 'job-title-link' }, job.title || 'Untitled job', icon('arrow-up-right', 'icon icon-sm'))
          : h('span', { text: job.title || 'Untitled job' })),
        h('div', { class: 'job-meta' },
          h('span', { class: 'job-company', text: job.company || 'Company not given' }),
          h('span', { class: 'pill job-platform', text: job.platform_name || job.platform || 'Email' }),
          ...meta.map(text => h('span', { text })))),
      band ? h('span', { class: 'job-score', dataset: { band }, title: job.why || '' }, h('strong', { text: String(Math.round(job.score)) }), h('small', { text: '/100 match' }))
        : h('span', { class: 'job-score', dataset: { band: 'none' } }, h('small', { text: 'Not scored' }))),
    job.why ? h('p', { class: 'job-why', text: job.why }) : null,
    job.gaps?.length ? h('div', { class: 'job-gaps' }, h('strong', { text: 'Gaps' }), chips(job.gaps, 'jobs-gaps')) : null,
    chips(job.skills, 'jobs-skills'),
    job.state === 'applied' && job.applied_at ? h('p', { class: 'job-applied small', text: `Applied ${stamp(job.applied_at)}.` }) : null,
    h('div', { class: 'job-actions' }, buttons,
      extra.length ? h('span', { class: 'job-more-links' }, extra.slice(0, 4).map((link, index) => h('a', { href: link, target: '_blank', rel: 'noopener noreferrer', class: 'text-link small', text: `link ${index + 2}` }))) : null),
    h('p', { class: 'job-source small muted', text: source }),
    h('p', { class: 'job-feedback field-error', role: 'status', hidden: true }));
}

export function renderJobs(arg = '') {
  const initial = TABS.some(([key]) => key === arg) ? arg : S.jobsTab || 'new';
  let tab = initial, data = null, shown = PAGE, query = '', request = 0;
  const counts = h('div', { class: 'jobs-tabs' });
  const summary = h('div', { class: 'jobs-summary' });
  const body = h('div', { class: 'jobs-body', 'aria-live': 'polite' }, loadingState('Loading your job list…'));
  const refresh = h('button', { class: 'btn', type: 'button', onclick: () => load(true) }, icon('refresh', 'icon icon-sm'), 'Refresh');
  const check = quickButton('joblist', 'Check job alerts now', {}, {
    tone: 'primary',
    confirm: { title: 'Check job alerts now?', body: 'Idrjo reads new job-alert emails in Gmail with your app password and adds the jobs to this list. It does not open any job site.', ok: 'Check now' },
  });
  check.prepend(icon('bell', 'icon icon-sm'));
  const checkBoards = quickButton('company_boards', 'Check company boards now', {}, {
    confirm: { title: 'Check company boards now?', body: 'Idrjo reads the public job boards of the companies in company_boards.txt and adds the openings that match you to this list. No account is used and no job site is opened.', ok: 'Check now' },
  });
  checkBoards.prepend(icon('globe', 'icon icon-sm'));
  let editingGmail = false;
  const gmailBox = connectGmailBox({
    onConnected: async reply => {
      editingGmail = false;
      toast(`Gmail connected (${reply.account}). Next: check your job alerts.`, 'ok', 4000);
      await load(true);
      check.click(); // the usual Check job alerts now, with its confirmation
    },
    onCancel: () => { editingGmail = false; draw(); },
  });
  const changeGmail = () => { editingGmail = true; draw(); gmailBox.focus(); };
  const search = h('input', { type: 'search', class: 'input jobs-search', placeholder: 'Search title, company or skill…', 'aria-label': 'Search the job list',
    oninput: event => { query = event.target.value.trim().toLowerCase(); shown = PAGE; draw(); } });

  function draw() {
    if (!data) return;
    const tally = { new: 0, applied: 0, skipped: 0, ...(data.counts || {}) };
    counts.replaceChildren(segmented('Job list view', TABS.map(([key, label]) => [key, `${label} (${num(tally[key] || 0)})`]), tab, value => {
      tab = value; S.jobsTab = value; shown = PAGE; draw();
    }));
    const checked = stamp(data.last_check);
    summary.replaceChildren(
      h('p', { class: 'jobs-rule' }, data.safe_mode
        ? `Jobs come from your job-alert emails and company career pages. Idrjo applies to good company-page matches itself; it never opens ${siteList(data.safe_mode_sites)}, so you apply there yourself and mark it here.`
        : 'Jobs come from your job-alert emails and company career pages. Idrjo applies to good company-page matches itself; for the rest, apply on the site, then mark it here.'),
      gmailNotice(data, gmailBox, editingGmail, changeGmail),
      h('p', { class: 'jobs-checked small muted', text: checked ? `Last checked ${checked}` : 'Not checked yet' }),
      h('p', { class: 'jobs-boards small muted' }, icon('globe', 'icon icon-sm'), boardsSummary(data.boards, stamp)));
    const rows = visibleJobs(data.jobs || [], tab, query);
    if (!rows.length) {
      const message = query ? 'No jobs match this search.'
        : tab === 'new' ? 'No new jobs yet. Press Check company boards now to read the companies’ own job boards. For alert emails, turn on job alerts in each site’s own settings (LinkedIn, Naukri and the other boards) with email notifications on, then press Check job alerts now.'
          : tab === 'applied' ? 'Jobs you mark with “I applied” show up here and count in Applications.'
            : 'Jobs you hide with “Not for me” show up here. You can restore them.';
      body.replaceChildren(empty(message, query ? h('button', { class: 'btn', type: 'button', text: 'Clear search', onclick: () => { query = ''; search.value = ''; draw(); } }) : null));
      return;
    }
    const visible = rows.slice(0, shown);
    const more = rows.length - visible.length;
    body.replaceChildren(...[h('div', { class: 'jobs-cards' }, visible.map(job => jobCard(job, act))),
      more > 0 ? h('button', { class: 'btn jobs-more', type: 'button', text: `Show ${Math.min(PAGE, more)} more (${num(more)} left)`, onclick: () => { shown += PAGE; draw(); } }) : null].filter(Boolean));
  }

  async function load(fresh = false) {
    const ticket = ++request;
    refresh.disabled = true; body.setAttribute('aria-busy', 'true');
    if (!data) body.replaceChildren(loadingState('Loading your job list…'));
    try {
      const reply = await api('/api/jobs', undefined, { fresh });
      if (ticket !== request) return;
      data = reply; draw();
    } catch (error) {
      if (ticket !== request || error.name === 'AbortError') return;
      body.replaceChildren(errorState(explainJobsError(error), () => load(true)));
    } finally {
      if (ticket === request) { refresh.disabled = false; body.setAttribute('aria-busy', 'false'); }
    }
  }

  let pending = false;
  async function act(job, change, trigger) {
    if (pending) return;
    const card = trigger?.closest('.job-card');
    const feedback = card?.querySelector('.job-feedback');
    if (change === 'applied') {
      const ok = await confirmDialog({
        title: 'Mark this job as applied?',
        body: `Do this after you sent the application on ${job.platform === 'company' ? 'the company’s own site' : job.platform_name || 'the site'}. Idrjo adds it to Applications so it counts with the rest.`,
        ok: 'Yes, I applied',
      });
      if (!ok) return;
    }
    pending = true;
    card?.querySelectorAll('button').forEach(button => { button.disabled = true; });
    if (feedback) { feedback.hidden = true; feedback.textContent = ''; }
    try {
      if (change === 'applied') await api('/api/jobs/applied', { id: job.id });
      else await api('/api/jobs/state', { id: job.id, state: change });
      toast(change === 'applied' ? 'Marked as applied. It now counts in Applications.' : change === 'skipped' ? 'Moved to Not for me.' : 'Restored to New.', 'ok', 3000);
      pending = false;
      await load(true);
    } catch (error) {
      pending = false;
      if (error.name === 'AbortError') return;
      card?.querySelectorAll('button').forEach(button => { button.disabled = false; });
      if (feedback) { feedback.textContent = error.message; feedback.hidden = false; }
      else toast(error.message, 'error');
    }
  }

  load();
  return h('div', { class: 'page jobs-page' },
    h('header', { class: 'page-head' },
      h('div', {}, h('p', { class: 'eyebrow', text: 'FROM JOB ALERTS AND COMPANY BOARDS' }), h('h1', { text: 'Job list' }),
        h('p', { class: 'lead', text: 'New openings from your alert emails and from companies’ own job boards.' })),
      h('div', { class: 'jobs-head-actions' }, refresh, checkBoards, check)),
    panel('Your jobs', { cls: 'jobs-panel' }, summary, h('div', { class: 'jobs-toolbar' }, counts, search), body));
}
