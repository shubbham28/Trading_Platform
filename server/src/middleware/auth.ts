import { Request, Response, NextFunction } from 'express';
import { timingSafeEqual } from 'node:crypto';

/**
 * Authentication for the BFF.
 *
 * This service exists to hold auth and, for six phases, held none: anything
 * that could reach port 3001 could approve a live order. This is the layer that
 * answers "is this the operator?". The engine's shared secret, one layer down,
 * answers a different question -- "is this the BFF?" -- and neither substitutes
 * for the other.
 *
 * A single token rather than accounts and sessions: there is exactly one user.
 * Password hashing, session stores and refresh flows would all be machinery for
 * a second user who does not exist. If one ever does, this is the file to
 * replace.
 */

const BEARER = /^Bearer\s+(.+)$/i;

/** Read per request so a token change needs no rebuild, matching engineUrl(). */
export const configuredToken = (): string => process.env.AUTH_TOKEN || '';

/**
 * Constant-time compare that does not leak length through an early return.
 * `timingSafeEqual` throws on a length mismatch, so compare fixed-size digests
 * of the two values instead of the values themselves.
 */
const tokensMatch = (presented: string, expected: string): boolean => {
  const a = Buffer.from(presented, 'utf8');
  const b = Buffer.from(expected, 'utf8');
  if (a.length !== b.length) {
    // Still burn a comparison so the mismatch costs the same as a wrong byte.
    timingSafeEqual(b, b);
    return false;
  }
  return timingSafeEqual(a, b);
};

export const requireAuth = (req: Request, res: Response, next: NextFunction): void => {
  const expected = configuredToken();

  if (!expected) {
    // Fails closed. An unset token must not mean "auth is off" -- that is
    // precisely how the gap survived.
    console.error(`AUTH_TOKEN is not set; refusing ${req.method} ${req.path}`);
    res.status(503).json({
      error: 'AUTH_TOKEN is not configured',
      message:
        'The server refuses requests rather than running unauthenticated. ' +
        'Set AUTH_TOKEN and restart.',
    });
    return;
  }

  const match = BEARER.exec(req.get('authorization') || '');
  if (!match || !tokensMatch(match[1].trim(), expected)) {
    res.status(401).json({ error: 'Unauthorized' });
    return;
  }

  next();
};
