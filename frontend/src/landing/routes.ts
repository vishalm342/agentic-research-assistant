// Public paths. Navigation between pages is plain links (full page loads),
// so no router dependency is needed.
export const ROUTES = {
  home: '/',
  /** The research workspace; requires a signed-in user. */
  app: '/app',
  signIn: '/sign-in',
  signUp: '/sign-up',
} as const
