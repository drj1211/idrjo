/** Pure helpers for the Job list (openings from job-alert emails and company job boards). No DOM, so node tests can import them. */

export const JOB_TABS = [['new', 'New'], ['applied', 'Applied'], ['skipped', 'Not for me']];

/** An http(s) address without credentials, or '' (never a javascript: or data: link). */
export function safeHref(value) {
  try {
    const url = new URL(String(value || ''));
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : '';
  } catch { return ''; }
}

/** 'strong' (70+), 'fair' (50-69), 'weak' (below 50) or '' when the job has no score. */
export function scoreBand(score) {
  if (score === null || score === undefined || score === '' || !Number.isFinite(Number(score))) return '';
  const value = Number(score);
  return value >= 70 ? 'strong' : value >= 50 ? 'fair' : 'weak';
}

/** The text the resume tailor starts from when only the alert's details are known. */
export function jobBrief(job = {}) {
  const lines = [
    [job.title, job.company].filter(Boolean).join(' at '),
    job.location ? `Location: ${job.location}` : '',
    job.experience ? `Experience: ${job.experience}` : '',
    job.salary ? `Salary: ${job.salary}` : '',
    job.skills?.length ? `Skills: ${job.skills.join(', ')}` : '',
    safeHref(job.url) ? `Job link: ${safeHref(job.url)}` : '',
  ].filter(Boolean);
  // A company board sends the posting itself; an alert email only its headline.
  const rest = String(job.description || '').trim() || 'Paste the full job description from the job page here for a better match.';
  return [...lines, '', rest].join('\n').trim();
}

/** The jobs on one tab that match a search over title, company, location, site and skills. */
export function visibleJobs(jobs = [], tab = 'new', query = '') {
  const words = String(query || '').trim().toLowerCase();
  return jobs.filter(job => (job.state || 'new') === tab && (!words ||
    [job.title, job.company, job.location, job.platform_name, job.ats_name, ...(job.skills || [])].join(' ').toLowerCase().includes(words)));
}

/** The display name from a From header ("LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>" -> "LinkedIn Job Alerts"). */
export function senderName(from) {
  const text = String(from || '').trim();
  return text.replace(/<[^>]*>/g, '').replace(/["']/g, '').trim() || text.replace(/[<>]/g, '');
}

/** Where a job on the list came from, for the line under its card. */
export function jobOrigin(job = {}) {
  if (job.platform === 'company') return `From ${job.company || 'the company'}’s own job board${job.ats_name ? ` (${job.ats_name})` : ''}`;
  return job.mail?.from ? `From ${senderName(job.mail.from)}` : 'From a job-alert email';
}

/** The company job boards' last reading in one sentence; `when` writes the time. */
export function boardsSummary(boards = {}, when = iso => iso) {
  if (!boards.checked_at) return 'Company job boards have not been read yet. Press Check company boards now.';
  if (boards.error && !boards.read) return `Company boards, ${when(boards.checked_at)}: ${boards.error}`;
  const failed = (boards.failed || []).filter(item => item?.name);
  const unread = failed.length > 2
    ? ` ${failed.length} could not be read: ${failed.slice(0, 2).map(item => item.name).join(', ')} and ${failed.length - 2} more.`
    : failed.map(item => ` ${item.name} could not be read: ${item.why || 'no answer'}.`).join('');
  return `Company boards: ${boards.read || 0} of ${boards.total || 0} read ${when(boards.checked_at)}, ${boards.matched || 0} openings match you.${unread}`;
}
