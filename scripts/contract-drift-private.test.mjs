import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { scanContract } from './contract-drift.mjs';

const path = '/api/settings/api-keys';
const calls = `
  declare function researchRequest(path: string, init?: {method?: string}): unknown;
  researchRequest('${path}');
  researchRequest('${path}', { method: 'POST' });
`;
const app = `from app.api.router import api_router as research_api_router
from app.core.auth import get_research_principal
private_dependencies = [
    Depends(get_research_principal),
]
app.include_router(
    research_api_router,
    prefix="/api",
    dependencies=private_dependencies,
)
`;
const mount = 'api_router.include_router(public_api.management_router, prefix="/settings", tags=["settings"])\n';
const handlers = `management_router = APIRouter(include_in_schema=False)
class CreateApiKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    scopes: list[str] | None = None
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)
    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=service.MAX_RATE_LIMIT)
@management_router.get("/api-keys")
def list_api_keys(db: Session = Depends(get_db)):
    pass
@management_router.post("/api-keys", status_code=201)
def create_api_key(body: CreateApiKeyIn, db: Session = Depends(get_db)):
    pass
`;

function fixture({ appSource = app, mountSource = mount, routeSource = handlers, routes = {}, client = calls } = {}) {
  const root = mkdtempSync(join(tmpdir(), 'contract-private-'));
  try {
    for (const [rel, contents] of Object.entries({
      'data-engine/main.py': appSource,
      'data-engine/app/api/router.py': mountSource,
      'data-engine/app/api/routes/public_api.py': routeSource,
      'data-engine/openapi.json': JSON.stringify({ paths: routes }),
      'lib/fixture.ts': client,
    })) {
      const name = join(root, rel);
      mkdirSync(dirname(name), { recursive: true });
      writeFileSync(name, contents);
    }
    return scanContract({ root });
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

test('two exact authenticated, excluded operations are reported separately as private', () => {
  const result = fixture();
  assert.deepEqual(result.findings, []);
  assert.deepEqual(result.stats.privateChecked.map((x) => x.endpoint), [`GET ${path}`, `POST ${path}`]);
  assert.equal(result.stats.unmatchedCount, 0);
});

test('does not hide wrong methods or another endpoint under the same prefix', () => {
  const result = fixture({ client: `${calls}\nresearchRequest('${path}', {method:'PATCH'});\nresearchRequest('${path}/other');` });
  assert.deepEqual(result.findings.map(({ kind, endpoint }) => [kind, endpoint]), [
    ['ENDPOINT_NOT_IN_SPEC', `PATCH ${path}`], ['ENDPOINT_NOT_IN_SPEC', `GET ${path}/other`],
  ]);
});

test('fails closed when the auth dependency or the private mount changes', () => {
  for (const options of [{ appSource: app.replace('Depends(get_research_principal),', '# Depends(get_research_principal),') }, { mountSource: '' }]) {
    const result = fixture(options);
    assert.ok(result.findings.some((f) => f.kind === 'PRIVATE_CONTRACT_UNVERIFIED'));
    assert.equal(result.findings.filter((f) => f.kind === 'ENDPOINT_NOT_IN_SPEC').length, 2);
    assert.deepEqual(result.stats.privateChecked, []);
  }
});

test('fails closed when a backend method is removed or loses its private exclusion', () => {
  for (const routeSource of [handlers.replace('management_router.post', 'management_router.patch'), handlers.replace('include_in_schema=False', 'include_in_schema=True')]) {
    const result = fixture({ routeSource });
    assert.ok(result.findings.some((f) => f.kind === 'PRIVATE_CONTRACT_UNVERIFIED'));
    assert.deepEqual(result.stats.privateChecked, []);
  }
});

test('fails closed when the POST body contract drifts without a public schema', () => {
  const result = fixture({ routeSource: handlers.replace('max_length=120', 'max_length=70') });
  assert.ok(result.findings.some((f) => f.kind === 'PRIVATE_CONTRACT_UNVERIFIED'));
  assert.deepEqual(result.stats.privateChecked, []);
});

test('fails on a leaked private route even if there are no frontend calls', () => {
  for (const leakedPath of [path, `${path}/{key_id}`]) {
    const result = fixture({ client: '', routes: { [leakedPath]: { get: {} } } });
    assert.equal(result.findings[0]?.kind, 'PRIVATE_CONTRACT_UNVERIFIED');
    assert.deepEqual(result.stats.privateChecked, []);
  }
});
