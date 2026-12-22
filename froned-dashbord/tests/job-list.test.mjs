import test from 'node:test';
import assert from 'node:assert/strict';
import { JOB_TABS, safeHref, scoreBand, jobBrief, visibleJobs, senderName } from '../app/js/job-list.js';
import { safeModeBlocked, connectionBlocked, safeModeDetail, SAFE_MODE_REASON } from '../app/js/safe-mode.js';

const jobs = [
  { id: 'linkedin:1', state: 'new', title: 'AI Engineer', company: 'Acme', location: 'Bengaluru', platform_name: 'LinkedIn', skills: ['Python', 'LLMs'] },
  { id: '2', state: 'new', title: 'Data Engineer', company: 'Beta', platform_name: 'Naukri', skills: ['Spark'] },
  { id: 'hirist:3', state: 'applied', title: 'ML Engineer', company: 'Gamma', platform_name: 'Hirist' },
  { id: 'cutshort:4', state: 'skipped', title: 'Backend Engineer', company: 'Delta', platform_name: 'Cutshort' },
  { id: 'x', title: 'No state yet', company: 'Epsilon' },
];

test('tabs are New, Applied and Not for me, in that order', () => {
  assert.deepEqual(JOB_TABS.map(([key]) => key), ['new', 'applied', 'skipped']);
  assert.deepEqual(JOB_TABS.map(([, label]) => label), ['New', 'Applied', 'Not for me']);
});

test('each tab shows its own jobs and a search narrows by title, company, site or skill', () => {
  assert.deepEqual(visibleJobs(jobs, 'new').map(job => job.id), ['linkedin:1', '2', 'x']);
  assert.deepEqual(visibleJobs(jobs, 'applied').map(job => job.id), ['hirist:3']);
  assert.deepEqual(visibleJobs(jobs, 'skipped').map(job => job.id), ['cutshort:4']);
  assert.deepEqual(visibleJobs(jobs, 'new', 'spark').map(job => job.id), ['2']);
  assert.deepEqual(visibleJobs(jobs, 'new', '  LINKEDIN ').map(job => job.id), ['linkedin:1']);
  assert.deepEqual(visibleJobs(jobs, 'new', 'acme').map(job => job.id), ['linkedin:1']);
  assert.deepEqual(visibleJobs(jobs, 'new', 'nothing like this'), []);
});

test('only plain web links are opened from a job card', () => {
  assert.equal(safeHref('https://www.linkedin.com/jobs/view/123/'), 'https://www.linkedin.com/jobs/view/123/');
  assert.equal(safeHref('http://example.com/job'), 'http://example.com/job');
  for (const bad of ['javascript:alert(1)', 'data:text/html,hi', 'https://user:pass@example.com/', 'not a url', '', null, undefined]) {
    assert.equal(safeHref(bad), '', String(bad));
  }
});

test('score bands follow the 70 and 50 marks and an unscored job has none', () => {
  assert.equal(scoreBand(91), 'strong');
  assert.equal(scoreBand(70), 'strong');
  assert.equal(scoreBand(69.5), 'fair');
  assert.equal(scoreBand(50), 'fair');
  assert.equal(scoreBand(12), 'weak');
  assert.equal(scoreBand(0), 'weak');
  for (const none of [null, undefined, '', 'n/a', NaN]) assert.equal(scoreBand(none), '', String(none));
});

test('the resume tailor gets the alert details and a prompt for the full description', () => {
  const brief = jobBrief({ title: 'AI Engineer', company: 'Acme', location: 'Bengaluru', experience: '3-5 yrs',
    skills: ['Python', 'LLMs'], url: 'https://www.naukri.com/job-listings-ai-engineer-acme-123456' });
  assert.equal(brief, [
    'AI Engineer at Acme', 'Location: Bengaluru', 'Experience: 3-5 yrs', 'Skills: Python, LLMs',
    'Job link: https://www.naukri.com/job-listings-ai-engineer-acme-123456', '',
    'Paste the full job description from the job page here for a better match.',
  ].join('\n'));
  assert.equal(jobBrief({ title: 'Role', url: 'javascript:alert(1)' }), 'Role\n\nPaste the full job description from the job page here for a better match.');
  assert.equal(jobBrief({}), 'Paste the full job description from the job page here for a better match.');
});

test('the alert sender shows as its display name', () => {
  assert.equal(senderName('LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>'), 'LinkedIn Job Alerts');
  assert.equal(senderName('"Naukri" <jobalert@naukri.com>'), 'Naukri');
  assert.equal(senderName('<info@hirist.tech>'), 'info@hirist.tech');
  assert.equal(senderName(''), '');
});

test('safe mode blocks only the bots the server names, and only while it is on', () => {
  const data = { safe_mode: true, safe_mode_blocked: ['naukri', 'linkedin_profile'] };
  assert.equal(safeModeBlocked({ id: 'naukri' }, data), true);
  assert.equal(safeModeBlocked({ id: 'linkedin_profile' }, data), true);
  assert.equal(safeModeBlocked({ id: 'startups' }, data), false);
  assert.equal(safeModeBlocked({ id: 'naukri' }, { ...data, safe_mode: false }), false);
  assert.equal(safeModeBlocked({ id: 'naukri' }, undefined), false);
  assert.equal(safeModeBlocked(undefined, data), false);
});

test('a blocked connection can only close its window: it never signs in or loads the site', () => {
  const row = { id: 'naukri', label: 'Naukri', safe_mode_blocked: true };
  for (const operation of ['open', 'check', 'switch', 'disconnect']) assert.equal(connectionBlocked(row, operation), true, operation);
  assert.equal(connectionBlocked(row, 'close'), false);
  assert.equal(connectionBlocked({ id: 'naukri' }, 'open'), false);
  assert.match(safeModeDetail(row), /never opens Naukri/);
  assert.match(safeModeDetail({ id: 'google', label: 'Google / Gmail' }), /app password/);
  assert.equal(SAFE_MODE_REASON, 'Safe mode: you do this by hand');
});
