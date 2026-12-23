// Report uncaught browser errors to Sentry.
//
// The server renders <meta name="sentry-dsn"> only in production when a DSN is
// configured, so this is a no-op in development and tests.

import * as Sentry from '@sentry/browser';

const meta = document.querySelector('meta[name="sentry-dsn"]');

if (meta && meta.content) {
  Sentry.init({
    dsn: meta.content,
    environment: meta.dataset.environment || 'production',
    // Errors only: no performance tracing or session replay.
    tracesSampleRate: 0,
    // Only report errors from our own scripts, not browser extensions or
    // third-party code injected into the page.
    allowUrls: [window.location.origin],
    ignoreErrors: [
      // Benign browser noise.
      'ResizeObserver loop limit exceeded',
      'ResizeObserver loop completed with undelivered notifications',
      // Flaky networks and users navigating away mid-request.
      'Failed to fetch',
      'NetworkError when attempting to fetch resource.',
      'Load failed',
      'AbortError',
    ],
  });
}
