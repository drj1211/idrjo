/** One account policy for routes, navigation, shortcuts and private prefetches.
 * The API remains authoritative; the UI never assumes access before identity loads.
 */
export const AUTH_ROUTES = new Set(['login', 'signup', 'forgot', 'reset', 'verify', 'resend']);
export const ACCOUNT_ROUTES = new Set([...AUTH_ROUTES, 'plans', 'account', 'admin']);

const ROUTES = {
  overview: {},
  files: { module: 'profile' },
  records: { module: 'applications' },
  // Read from this computer's Gmail and ledger, so it needs the local runtime like the bots.
  jobs: { module: 'applications', runtime: true },
  companies: { module: 'research', runtime: true },
  data: { module: 'files' },
  bots: { module: 'automations', runtime: true },
  pipeline: { module: 'automations', runtime: true },
  todo: { module: 'automations', runtime: true },
  naukri: { module: 'automations', runtime: true },
  boards: { module: 'automations', runtime: true },
  sites: { module: 'automations', runtime: true },
  profile: { module: 'automations', runtime: true },
  linkedin: { module: 'outreach', runtime: true },
  'linkedin-profile': { module: 'outreach', runtime: true },
  outreach: { module: 'outreach', runtime: true },
  resume: { module: 'resumes', runtime: true },
  research: { module: 'research' },
  study: { module: 'learning', runtime: true },
  learning: { module: 'learning', runtime: true },
  analytics: { module: 'analytics' },
  reports: { module: 'analytics', runtime: true },
  diagnostics: { module: 'analytics', runtime: true },
  setup: {},
  onboarding: {},
  connections: {},
  plans: { account: true },
  account: { account: true },
  admin: { account: true, admin: true },
};
const GROUPS = [
  ['WORKSPACE', ['overview', 'bots', 'pipeline', 'todo', 'records', 'jobs']],
  ['KNOWLEDGE & DATA', ['learning', 'companies', 'data', 'analytics', 'reports', 'diagnostics']],
  ['PERSONAL', ['files', 'connections', 'onboarding', 'setup']],
  ['ACCOUNT', ['plans', 'account', 'admin']],
];
const BOT_ROUTES = ['naukri', 'boards', 'sites', 'profile', 'linkedin', 'linkedin-profile', 'outreach', 'resume'];

export function routeAccess(route, context = {}) {
  const name = typeof route === 'string' ? route : route.name;
  if (name === 'not-found') return { kind: 'not-found' };
  if (!context.accountMode) return { kind: 'loading' };
  if (context.accountMode === 'local' && context.legacyAccess && ACCOUNT_ROUTES.has(name)) {
    return { kind: 'redirect', route: ['account', 'onboarding'].includes(name)
      ? { name: 'files', arg: 'profile' } : { name: 'overview', arg: '' } };
  }
  if (AUTH_ROUTES.has(name)) return { kind: 'allowed' };
  const part = typeof route === 'object' ? route.arg?.split('/')[0] : '';
  const courseReader = typeof route === 'object' && /^read\/interview(?:%2f|\/)day-/i.test(route.arg || '');
  const rule = name === 'learning' && ['library', 'read', 'resume'].includes(part) && !courseReader
    ? { module: 'research' } : name === 'learning' && (courseReader || ['', 'plan', 'dsa', 'weekly', 'discover', 'bookmarks', 'notes', 'progress'].includes(part))
      ? { module: 'learning' } : ROUTES[name];
  if (!rule) return { kind: 'forbidden' };
  if (context.accountMode === 'local') {
    return { kind: context.legacyAccess && !rule.account ? 'allowed' : 'forbidden', module: rule.module };
  }
  if (context.accountMode !== 'accounts' || !context.user) return { kind: 'login' };
  if (name === 'learning' && !part && !context.legacyAccess && context.user.role !== 'admin'
      && !context.user.modules?.includes('learning') && context.user.modules?.includes('research')) {
    return { kind: 'redirect', route: { name: 'learning', arg: 'library' } };
  }
  if (rule.admin && context.user.role !== 'admin') return { kind: 'forbidden' };
  // The combined editor's profile tab and private file tabs use distinct core modules.
  const module = name === 'files' && typeof route === 'object' && route.arg && route.arg !== 'profile'
    ? 'files' : rule.module;
  if (module && context.user.role !== 'admin' && !context.user.modules?.includes(module)) {
    return { kind: 'upgrade', module };
  }
  if (rule.runtime && !context.legacyAccess) return { kind: 'runtime', module };
  return { kind: 'allowed', module };
}

// Local-only pages: they read this computer's settings, Gmail and ledger, so hosted accounts never list them.
const LOCAL_ONLY = new Set(['setup', 'jobs']);

function visibleRoute(name, context) {
  if (LOCAL_ONLY.has(name) && !context.legacyAccess) return false;
  const { kind } = routeAccess(name, context);
  return ['allowed', 'runtime'].includes(kind) || (name === 'learning' && kind === 'redirect');
}

export function navigationGroups(context = {}, { includeBotControls = false } = {}) {
  const groups = includeBotControls ? [...GROUPS, ['Bot controls', BOT_ROUTES]] : GROUPS;
  return groups.map(([title, names]) => [title, names.filter(name => visibleRoute(name, context))])
    .filter(([, names]) => names.length);
}

export function mobileRoutes(context = {}) {
  const preferred = context.legacyAccess
    ? ['overview', 'learning', 'bots', 'todo', 'analytics', 'records', 'data', 'files']
    : ['overview', 'records', 'data', 'files', 'bots', 'analytics'];
  return preferred.filter(name => visibleRoute(name, context)).slice(0, 4);
}

export function keyboardRoutes(context = {}) {
  if (AUTH_ROUTES.has(context.route?.name)) return [];
  return navigationGroups(context).flatMap(([, names]) => names).slice(0, 9);
}

export function routeLabel(name, context = {}) {
  return name === 'overview' && context.accountMode === 'accounts' && !context.legacyAccess
    ? 'Workspace' : null;
}

/** Return only a renderer the current account may load. */
export function preloadRoute(route, context = {}) {
  const name = typeof route === 'string' ? route : route.name;
  if (routeAccess(route, context).kind !== 'allowed' || ACCOUNT_ROUTES.has(name)) return null;
  if (!context.legacyAccess && ['overview', 'analytics'].includes(name)) return 'tenant-overview';
  if (!context.legacyAccess && name === 'setup') return null;
  return name;
}
