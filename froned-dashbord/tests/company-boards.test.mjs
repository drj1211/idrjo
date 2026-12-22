import test from 'node:test';
import assert from 'node:assert/strict';
import { jobOrigin, boardsSummary, jobBrief, visibleJobs } from '../app/js/job-list.js';

const when = iso => `at ${iso.slice(11, 16)}`;

test('a job says whether it came from a company board or an alert email', () => {
  assert.equal(jobOrigin({ platform: 'company', company: 'MongoDB', ats_name: 'Greenhouse' }), 'From MongoDB’s own job board (Greenhouse)');
  assert.equal(jobOrigin({ platform: 'company' }), 'From the company’s own job board');
  assert.equal(jobOrigin({ platform: 'linkedin', mail: { from: 'LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>' } }), 'From LinkedIn Job Alerts');
  assert.equal(jobOrigin({}), 'From a job-alert email');
});

test('the boards line says how many were read and when, and names the ones that failed', () => {
  assert.equal(boardsSummary({}, when), 'Company job boards have not been read yet. Press Check company boards now.');
  assert.equal(boardsSummary({ checked_at: '2026-12-03T09:00:00', total: 18, read: 17, matched: 76, failed: [{ name: 'Gone Co', why: 'no board by that name (HTTP 404)' }] }, when),
    'Company boards: 17 of 18 read at 09:00, 76 openings match you. Gone Co could not be read: no board by that name (HTTP 404).');
  const many = ['A', 'B', 'C', 'D'].map(name => ({ name, why: 'did not answer in time' }));
  assert.equal(boardsSummary({ checked_at: '2026-12-03T09:00:00', total: 18, read: 14, matched: 50, failed: many }, when),
    'Company boards: 14 of 18 read at 09:00, 50 openings match you. 4 could not be read: A, B and 2 more.');
  assert.equal(boardsSummary({ checked_at: '2026-12-03T09:00:00', total: 2, read: 0, error: 'No company board could be read.' }, when),
    'Company boards, at 09:00: No company board could be read.');
});

test('a board job hands its own posting to the resume tailor and its system to the search', () => {
  const job = { title: 'Flutter Developer', company: 'Acme', platform: 'company', platform_name: 'Company site', ats_name: 'Lever', state: 'new', description: 'Build the Acme app.' };
  assert.ok(jobBrief(job).endsWith('\n\nBuild the Acme app.'));
  assert.ok(jobBrief({ title: 'X' }).endsWith('Paste the full job description from the job page here for a better match.'));
  assert.deepEqual(visibleJobs([job], 'new', 'lever'), [job]);
});
