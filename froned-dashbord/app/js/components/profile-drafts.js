import { h } from '../dom.js';
import { icon } from '../icons.js';
import { api, accountRequestSignal } from '../api.js';
import { quickButton } from '../forms.js';
import { panel, empty, errorState, loadingState } from './panel.js';
import { toast } from './toast.js';
import { num } from '../format.js';

/** "Draft to paste on Naukri / LinkedIn": profile text written from the resume, copied by hand.
 *  Idrjo never opens these sites; the person pastes each field into their own profile. */
const SITE = {
  naukri: {
    title: 'Draft to paste on Naukri',
    sub: 'Written from your resume, to paste into your Naukri profile yourself. The headline and summary also fit Hirist, Instahyre, Cutshort and Wellfound.',
    fields: [['headline', 'Resume headline'], ['summary', 'Profile summary']],
    skills: ['key_skills', 'Key skills'],
    roleLimit: '',
  },
  linkedin: {
    title: 'Draft to paste on LinkedIn',
    sub: 'Idrjo doesn’t open LinkedIn, so you paste these yourself.',
    fields: [['headline', 'Headline'], ['about', 'About']],
    skills: ['skills', 'Skills'],
    roleLimit: 'role',
  },
};

/** Copy with the Clipboard API, falling back to a hidden textarea where it is unavailable. */
export async function copyText(text) {
  try {
    if (navigator.clipboard?.writeText) { await navigator.clipboard.writeText(text); return true; }
  } catch { /* Fall back below. */ }
  const area = h('textarea', { class: 'visually-hidden-copy', 'aria-hidden': 'true', readOnly: true });
  area.value = text;
  document.body.append(area);
  area.select();
  let copied = false;
  try { copied = document.execCommand('copy'); } catch { copied = false; }
  area.remove();
  return copied;
}

function copyButton(text, label) {
  return h('button', { class: 'btn btn-sm draft-copy', type: 'button', 'aria-label': `Copy ${label}`, disabled: !text,
    onclick: async event => {
      const button = event.currentTarget;
      const ok = await copyText(text);
      toast(ok ? `${label} copied.` : 'Could not copy. Select the text and copy it yourself.', ok ? 'ok' : 'error', 2500);
      if (ok) { button.replaceChildren(icon('check', 'icon icon-sm'), 'Copied'); setTimeout(() => { if (button.isConnected) button.replaceChildren(icon('copy', 'icon icon-sm'), 'Copy'); }, 1800); }
    } }, icon('copy', 'icon icon-sm'), 'Copy');
}

export function lengthNote(text, limit) {
  const used = [...String(text || '')].length;
  if (!limit) return h('span', { class: 'draft-count', text: `${num(used)} characters` });
  return h('span', { class: `draft-count${used > limit ? ' is-over' : ''}`, text: used > limit ? `${num(used)} / ${num(limit)} — ${num(used - limit)} too long` : `${num(used)} / ${num(limit)}` });
}

function textField(label, text, limit) {
  return h('div', { class: 'draft-field' },
    h('div', { class: 'draft-field-head' }, h('strong', { text: label }), lengthNote(text, limit), copyButton(text, label)),
    text ? h('p', { class: 'draft-text', text }) : h('p', { class: 'draft-text muted', text: 'Nothing written for this field.' }));
}

function skillsField(label, skills) {
  const list = (skills || []).filter(Boolean);
  return h('div', { class: 'draft-field' },
    h('div', { class: 'draft-field-head' }, h('strong', { text: label }), h('span', { class: 'draft-count', text: `${num(list.length)} skills` }), copyButton(list.join(', '), label)),
    list.length ? h('ul', { class: 'jobs-chips draft-skills' }, list.map(skill => h('li', { text: skill }))) : h('p', { class: 'draft-text muted', text: 'No skills listed.' }));
}

function rolesField(roles, limit) {
  const list = (roles || []).filter(role => role && (role.description || role.title));
  if (!list.length) return null;
  return h('div', { class: 'draft-roles' }, h('h3', { class: 'draft-roles-title', text: 'Work experience' }),
    list.map(role => {
      const name = [role.title, role.company].filter(Boolean).join(' at ') || 'Role';
      return textField(name, role.description || '', limit);
    }));
}

export function draftBody(site, data) {
  const spec = SITE[site];
  const draft = data?.[site] || {};
  const limits = data?.limits?.[site] || {};
  const written = data?.made_at ? new Date(data.made_at) : null;
  const when = written && Number.isFinite(written.getTime()) ? written.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '';
  return h('div', { class: 'draft-body' },
    h('p', { class: 'draft-meta small muted', text: [when ? `Written ${when}` : '', data?.path ? `Saved in ${data.path}` : ''].filter(Boolean).join(' · ') }),
    data?.ai === false ? h('p', { class: 'inline-notice', text: 'The AI was not available, so this comes straight from your resume. Read it before you paste.' }) : null,
    ...spec.fields.map(([key, label]) => textField(label, draft[key] || '', limits[key])),
    skillsField(spec.skills[1], draft[spec.skills[0]]),
    rolesField(draft.roles, spec.roleLimit ? limits[spec.roleLimit] : 0),
    draft.check?.length ? h('div', { class: 'draft-check' }, h('strong', { text: 'Check before you paste' }), h('ul', {}, draft.check.map(item => h('li', { text: item })))) : null);
}

export function draftsPanel(site, { cls = '' } = {}) {
  const spec = SITE[site];
  const scope = accountRequestSignal();
  const body = h('div', { class: 'draft-panel-body', 'aria-live': 'polite' }, loadingState('Loading your profile draft…', { compact: true }));
  const write = quickButton('drafts', 'Write new drafts', {}, {
    confirm: { title: 'Write new profile drafts?', body: 'Idrjo writes fresh Naukri and LinkedIn profile text from your resume and saved facts. It does not open either site; you paste the text yourself.', ok: 'Write drafts' },
  });
  write.prepend(icon('pen', 'icon icon-sm'));
  async function load(fresh = false) {
    try {
      const data = await api('/api/drafts', undefined, { fresh });
      if (scope.aborted) return;
      if (!data.exists) {
        body.replaceChildren(empty(data.error || 'No drafts yet. Press Write new drafts to make them from your resume.'));
        return;
      }
      body.replaceChildren(draftBody(site, data));
    } catch (error) {
      if (scope.aborted || error.name === 'AbortError') return;
      body.replaceChildren(errorState(error.status === 404
        ? 'The dashboard server is running older code and has no profile drafts yet. Restart the dashboard and reload this page.'
        : error.message, () => load(true)));
    }
  }
  load();
  return panel(spec.title, { sub: spec.sub, tools: write, cls: `draft-panel ${cls}`.trim() }, body);
}
