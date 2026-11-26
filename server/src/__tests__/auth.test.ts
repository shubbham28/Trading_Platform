import { describe, expect, it, beforeAll, afterAll } from 'vitest';
import request from 'supertest';
import http from 'node:http';
import type { AddressInfo } from 'node:net';

/**
 * Authentication on the BFF.
 *
 * The gap: for six phases anything that could reach this port could call
 * POST /api/approvals/:id/approve and put a live order on a real venue. The
 * service exists to hold auth and held none.
 *
 * `routes.test.ts` attaches the token to everything so it can test reachability.
 * This file is where the header is deliberately missing or wrong.
 */

const TOKEN = 'test-operator-token';
const ENGINE_SECRET = 'test-engine-secret';

let engine: http.Server;
let app: any;
const headersSeen: Array<Record<string, string | string[] | undefined>> = [];

beforeAll(async () => {
  engine = http.createServer((req, res) => {
    headersSeen.push(req.headers);
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ stub: true }));
  });
  await new Promise<void>((resolve) => engine.listen(0, resolve));
  const { port } = engine.address() as AddressInfo;

  process.env.PYTHON_BACKEND_URL = `http://127.0.0.1:${port}`;
  process.env.AUTH_TOKEN = TOKEN;
  process.env.ENGINE_SHARED_SECRET = ENGINE_SECRET;

  app = (await import('../index')).default;
});

afterAll(async () => {
  await new Promise<void>((resolve) => engine.close(() => resolve()));
});

const bearer = (token: string) => `Bearer ${token}`;

describe('an /api request without the operator token is refused', () => {
  it('401s with no Authorization header at all', async () => {
    const response = await request(app).get('/api/bots');
    expect(response.status).toBe(401);
  });

  it('401s on the approvals route, which is the one that matters', async () => {
    const response = await request(app).post('/api/approvals/1/approve').send({});
    expect(response.status).toBe(401);
  });

  it('401s on a wrong token', async () => {
    const response = await request(app)
      .get('/api/bots')
      .set('Authorization', bearer('not-the-token'));
    expect(response.status).toBe(401);
  });

  it('401s on a token that is a prefix of the real one', async () => {
    const response = await request(app)
      .get('/api/bots')
      .set('Authorization', bearer(TOKEN.slice(0, -1)));
    expect(response.status).toBe(401);
  });

  it('401s on the raw token without the Bearer scheme', async () => {
    const response = await request(app).get('/api/bots').set('Authorization', TOKEN);
    expect(response.status).toBe(401);
  });

  it('does not reach the engine when it refuses', async () => {
    headersSeen.length = 0;
    await request(app).get('/api/bots');
    expect(headersSeen).toHaveLength(0);
  });
});

describe('a correct token is accepted', () => {
  it('passes the request through', async () => {
    const response = await request(app)
      .get('/api/bots')
      .set('Authorization', bearer(TOKEN));
    expect(response.status).toBe(200);
  });

  it('forwards the engine secret, not the operator token', async () => {
    // Two different questions: the operator proves who they are to the BFF, the
    // BFF proves what it is to the engine. Passing the operator's token down
    // would make the engine's guard depend on the BFF's.
    headersSeen.length = 0;
    await request(app).get('/api/bots').set('Authorization', bearer(TOKEN));
    expect(headersSeen).toHaveLength(1);
    expect(headersSeen[0]['x-engine-secret']).toBe(ENGINE_SECRET);
    expect(JSON.stringify(headersSeen[0])).not.toContain(TOKEN);
  });
});

describe('an unset AUTH_TOKEN fails closed', () => {
  it('503s rather than waving every request through', async () => {
    // The failure mode that let this gap survive: "auth is off because nobody
    // configured it". 503 and not 401 because the fault is the server's.
    const good = process.env.AUTH_TOKEN;
    delete process.env.AUTH_TOKEN;
    try {
      const response = await request(app)
        .get('/api/bots')
        .set('Authorization', bearer(TOKEN));
      expect(response.status).toBe(503);
      expect(response.body.error).toMatch(/AUTH_TOKEN/);
    } finally {
      process.env.AUTH_TOKEN = good;
    }
  });

  it('still refuses an empty token presented against an empty setting', async () => {
    const good = process.env.AUTH_TOKEN;
    process.env.AUTH_TOKEN = '';
    try {
      const response = await request(app).get('/api/bots').set('Authorization', 'Bearer ');
      expect(response.status).toBe(503);
    } finally {
      process.env.AUTH_TOKEN = good;
    }
  });
});

describe('/health stays open', () => {
  it('answers without a token, so a monitor can reach it', async () => {
    const response = await request(app).get('/health');
    expect(response.status).toBe(200);
  });

  it('does not echo the token', async () => {
    const response = await request(app).get('/health');
    expect(JSON.stringify(response.body)).not.toContain(TOKEN);
  });
});
