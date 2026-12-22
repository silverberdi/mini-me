import { expect, test } from '@playwright/test';
import { execFileSync, spawn, ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';

test.use({ serviceWorkers: 'allow' });

const REPO_ROOT = path.resolve(process.cwd(), '..');
const SCRIPTS_DIR = path.join(REPO_ROOT, 'scripts');
const BROWSER_DIST = path.join(REPO_ROOT, 'frontend', 'dist', 'minime-frontend', 'browser');

function runPy(args: string[]): string {
  return execFileSync('python3', args, { cwd: REPO_ROOT, encoding: 'utf8' });
}

function runDeploy(args: string[]): { status: number; stdout: string; stderr: string } {
  try {
    const stdout = execFileSync('bash', [path.join(SCRIPTS_DIR, 'deploy_release.sh'), ...args], {
      cwd: REPO_ROOT,
      encoding: 'utf8',
    });
    return { status: 0, stdout, stderr: '' };
  } catch (err: unknown) {
    const e = err as { status?: number; stdout?: string; stderr?: string };
    return {
      status: e.status ?? 1,
      stdout: e.stdout ?? '',
      stderr: e.stderr ?? '',
    };
  }
}

function makeTarGz(srcDir: string, outTar: string): void {
  execFileSync('tar', ['-czf', outTar, '-C', srcDir, '.']);
}

test('independent API & PWA release, asset retention, and per-component rollback in private same-origin env', async ({
  context,
  page,
}) => {
  expect(fs.existsSync(BROWSER_DIST), `Expected compiled Angular dist at ${BROWSER_DIST}`).toBe(true);

  const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'minime-e2e-757-'));
  const deployPath = path.join(tmpRoot, 'deploy');
  fs.mkdirSync(deployPath, { recursive: true });

  // Build real API tarballs (v1, v2, v3-broken)
  const buildApiTar = (tag: string, sha: string, healthy: boolean): string => {
    const stage = path.join(tmpRoot, `stage-api-${tag}`);
    const apiMetaDir = path.join(stage, 'src', 'minime');
    fs.mkdirSync(apiMetaDir, { recursive: true });
    fs.writeFileSync(
      path.join(apiMetaDir, 'api-version.json'),
      JSON.stringify({ component: 'api', version: tag.replace(/^v/, ''), commit_sha: sha, healthy })
    );
    const tarPath = path.join(tmpRoot, `minime-api-${tag}.tar.gz`);
    makeTarGz(stage, tarPath);
    return tarPath;
  };

  // Build real PWA tarballs based on actual compiled Angular browser dist
  const buildPwaTar = (
    tag: string,
    sha: string,
    extraChunkName: string,
    brokenMissingAsset?: string
  ): string => {
    const stage = path.join(tmpRoot, `stage-pwa-${tag}`);
    fs.cpSync(BROWSER_DIST, stage, { recursive: true });
    fs.writeFileSync(
      path.join(stage, 'version.json'),
      JSON.stringify({ component: 'pwa', version: tag.replace(/^v/, ''), commit_sha: sha })
    );
    fs.writeFileSync(path.join(stage, extraChunkName), `console.log("${tag}");\n`);
    const hashTable: Record<string, string> = {
      '/index.html': `h-idx-${tag}`,
      '/version.json': `h-ver-${tag}`,
      [`/${extraChunkName}`]: `h-chunk-${tag}`,
    };
    if (brokenMissingAsset) {
      hashTable[brokenMissingAsset] = 'h-missing';
    }
    fs.writeFileSync(path.join(stage, 'ngsw.json'), JSON.stringify({ configVersion: 1, hashTable }));
    const tarPath = path.join(tmpRoot, `minime-pwa-${tag}.tar.gz`);
    makeTarGz(stage, tarPath);
    return tarPath;
  };

  const apiV1 = buildApiTar('v1.0.0', 'api-sha-1', true);
  const apiV2 = buildApiTar('v1.0.1', 'api-sha-2', true);
  const apiV3Broken = buildApiTar('v1.0.2', 'api-sha-3', false);

  const pwaV1 = buildPwaTar('v1.0.0', 'pwa-sha-1', 'chunk-V1.js');
  const pwaV2 = buildPwaTar('v1.0.1', 'pwa-sha-2', 'chunk-V2.js');
  const pwaV3Broken = buildPwaTar('v1.0.2', 'pwa-sha-3', 'chunk-V3.js', '/missing-asset-V3.js');

  // Start private same-origin Python server serving API from current-api and PWA from current-pwa
  const serverScript = path.join(tmpRoot, 'private_origin_server.py');
  fs.writeFileSync(
    serverScript,
    `import json, os, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEPLOY = Path(sys.argv[1])
PORT = int(sys.argv[2])
API_PID = os.getpid()

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, fmt, *args):
        return
    def _api_meta(self):
        p = (DEPLOY / "current-api" / "src" / "minime" / "api-version.json")
        if p.is_file():
            return json.loads(p.read_text())
        return {"version": "0.0.0", "commit_sha": "none", "healthy": True}
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/health":
            meta = self._api_meta()
            status = "healthy" if meta.get("healthy", True) else "unhealthy"
            body = json.dumps({"status": status, "commit_sha": meta["commit_sha"], "pid": API_PID}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/v1/auth/me":
            body = json.dumps({"authenticated": True, "email": "op@mini-me.local", "name": "Operator"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/v1/dashboard/overview":
            meta = self._api_meta()
            body = json.dumps({"active_runs": [{"run_id": "run-active-757", "status": "RUNNING"}], "api_sha": meta["commit_sha"], "projects": [], "recent_runs": []}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/api/v1/"):
            body = json.dumps({"items": [], "projects": [], "runs": [{"run_id": "run-active-757", "status": "RUNNING"}], "providers": {}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/v1/events":
            meta = self._api_meta()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(f"event: app.version\\ndata: {json.dumps(meta)}\\n\\n".encode())
            self.wfile.flush()
            time.sleep(0.5)
            return
        pwa_root = (DEPLOY / "current-pwa").resolve()
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (pwa_root / rel).resolve()
        if not target.is_file() or (pwa_root not in target.parents and target != pwa_root):
            if "." not in rel:
                target = pwa_root / "index.html"
            else:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        data = target.read_bytes()
        ctype = "application/octet-stream"
        if target.suffix == ".html": ctype = "text/html; charset=utf-8"
        elif target.suffix == ".js": ctype = "application/javascript"
        elif target.suffix == ".css": ctype = "text/css"
        elif target.suffix == ".json": ctype = "application/json"
        elif target.suffix == ".webmanifest": ctype = "application/manifest+json"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
`
  );

  // Pick a free ephemeral port
  const port = await new Promise<number>((resolvePort) => {
    const srv = http.createServer();
    srv.listen(0, '127.0.0.1', () => {
      const addr = srv.address();
      const p = typeof addr === 'object' && addr ? addr.port : 18757;
      srv.close(() => resolvePort(p));
    });
  });

  const proc: ChildProcess = spawn('python3', [serverScript, deployPath, String(port)], {
    stdio: 'ignore',
  });
  const origin = `http://127.0.0.1:${port}`;

  try {
    // Wait until socket responds (even 404 before first deploy)
    for (let i = 0; i < 30; i++) {
      try {
        await fetch(`${origin}/health`);
        break;
      } catch {
        await new Promise((r) => setTimeout(r, 100));
      }
    }

    // Initial v1 deploy of both components
    expect(
      runDeploy([
        '--component', 'api', '--archive', apiV1, '--deploy-path', deployPath,
        '--tag', 'v1.0.0', '--commit-sha', 'api-sha-1', '--origin-url', origin,
        '--skip-systemd', '--health-retries', '5', '--health-sleep', '0.1',
      ]).status
    ).toBe(0);

    expect(
      runDeploy([
        '--component', 'pwa', '--archive', pwaV1, '--deploy-path', deployPath,
        '--tag', 'v1.0.0', '--commit-sha', 'pwa-sha-1', '--origin-url', origin,
        '--health-retries', '5', '--health-sleep', '0.1',
      ]).status
    ).toBe(0);

    const healthV1 = await (await fetch(`${origin}/health`)).json();
    const apiPidBefore = healthV1.pid;

    // Open real compiled Angular PWA in Playwright with valid session cookie
    await context.addCookies([
      { name: 'minime_session', value: 'valid-e2e-session-token-757', url: origin },
    ]);
    await page.goto(origin, { waitUntil: 'domcontentloaded' });
    await page.evaluate(() => {
      (window as unknown as { __e2eSessionMarker: string }).__e2eSessionMarker = 'kept-without-reload';
    });

    const uiVersionBefore = await (await fetch(`${origin}/version.json`)).json();
    expect(uiVersionBefore.commit_sha).toBe('pwa-sha-1');

    // (a) API-only deploy: preserves session, UI version, and does not reload page
    expect(
      runDeploy([
        '--component', 'api', '--archive', apiV2, '--deploy-path', deployPath,
        '--tag', 'v1.0.1', '--commit-sha', 'api-sha-2', '--origin-url', origin,
        '--skip-systemd', '--health-retries', '5', '--health-sleep', '0.1',
      ]).status
    ).toBe(0);

    const markerAfterApiDeploy = await page.evaluate(
      () => (window as unknown as { __e2eSessionMarker?: string }).__e2eSessionMarker
    );
    expect(markerAfterApiDeploy).toBe('kept-without-reload');
    const uiVersionAfterApi = await (await fetch(`${origin}/version.json`)).json();
    expect(uiVersionAfterApi.commit_sha).toBe('pwa-sha-1');
    const overviewAfterApi = await (await fetch(`${origin}/api/v1/dashboard/overview`)).json();
    expect(overviewAfterApi.api_sha).toBe('api-sha-2');

    // (b) PWA-only deploy: preserves API PID and active run, serves retained v1 chunk without 404
    expect(
      runDeploy([
        '--component', 'pwa', '--archive', pwaV2, '--deploy-path', deployPath,
        '--tag', 'v1.0.1', '--commit-sha', 'pwa-sha-2', '--origin-url', origin,
        '--health-retries', '5', '--health-sleep', '0.1',
      ]).status
    ).toBe(0);

    const healthAfterPwa = await (await fetch(`${origin}/health`)).json();
    expect(healthAfterPwa.pid).toBe(apiPidBefore);
    expect(healthAfterPwa.commit_sha).toBe('api-sha-2');
    const overviewDuringPwa = await (await fetch(`${origin}/api/v1/dashboard/overview`)).json();
    expect(overviewDuringPwa.active_runs[0].run_id).toBe('run-active-757');

    const v1ChunkResp = await fetch(`${origin}/chunk-V1.js`);
    expect(v1ChunkResp.status).toBe(200);
    const uiVersionAfterPwa = await (await fetch(`${origin}/version.json`)).json();
    expect(uiVersionAfterPwa.commit_sha).toBe('pwa-sha-2');

    // (c) API rollback on /health failure preserves PWA SHA
    const apiFail = runDeploy([
      '--component', 'api', '--archive', apiV3Broken, '--deploy-path', deployPath,
      '--tag', 'v1.0.2', '--commit-sha', 'api-sha-3', '--origin-url', origin,
      '--skip-systemd', '--health-retries', '2', '--health-sleep', '0.1',
    ]);
    expect(apiFail.status).not.toBe(0);
    expect(fs.readFileSync(path.join(deployPath, '.deployed-api-sha'), 'utf8').trim()).toBe('api-sha-2');
    expect(fs.readFileSync(path.join(deployPath, '.deployed-pwa-sha'), 'utf8').trim()).toBe('pwa-sha-2');

    // (d) PWA rollback on manifest/asset failure preserves healthy API PID & SHA
    const pwaFail = runDeploy([
      '--component', 'pwa', '--archive', pwaV3Broken, '--deploy-path', deployPath,
      '--tag', 'v1.0.2', '--commit-sha', 'pwa-sha-3', '--origin-url', origin,
      '--health-retries', '2', '--health-sleep', '0.1',
    ]);
    expect(pwaFail.status).not.toBe(0);
    const healthAfterPwaRollback = await (await fetch(`${origin}/health`)).json();
    expect(healthAfterPwaRollback.pid).toBe(apiPidBefore);
    expect(fs.readFileSync(path.join(deployPath, '.deployed-api-sha'), 'utf8').trim()).toBe('api-sha-2');
    expect(fs.readFileSync(path.join(deployPath, '.deployed-pwa-sha'), 'utf8').trim()).toBe('pwa-sha-2');
  } finally {
    proc.kill('SIGTERM');
    fs.rmSync(tmpRoot, { recursive: true, force: true });
  }
});
