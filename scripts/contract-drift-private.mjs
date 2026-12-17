import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

const PATH = '/api/settings/api-keys';
const sourceFiles = {
  app: 'data-engine/main.py',
  mount: 'data-engine/app/api/router.py',
  handlers: 'data-engine/app/api/routes/public_api.py',
};

// This is a checked contract for two call sites, not a route exemption. If the
// supported mounting pattern changes, keep the drift red until it is reviewed.
export function readPrivateContract(root, publishedPaths) {
  const files = Object.fromEntries(Object.entries(sourceFiles).map(([k, v]) => [k, join(root, v)]));
  const active = Object.values(files).some(existsSync);
  const operations = new Set();
  const problems = [];
  if (!active) return { operations, problems }; // lightweight scanner fixture

  const fail = (file, detail) => {
    problems.push({ kind: 'PRIVATE_CONTRACT_UNVERIFIED', file, endpoint: PATH, detail });
    return { operations, problems };
  };
  for (const [name, file] of Object.entries(files)) {
    if (!existsSync(file)) return fail(sourceFiles[name], 'missing backend source');
  }
  const app = readFileSync(files.app, 'utf8');
  const mount = readFileSync(files.mount, 'utf8');
  const handlers = readFileSync(files.handlers, 'utf8');

  const appMount = /^app\.include_router\(\s*research_api_router,\s*prefix="\/api",\s*dependencies=private_dependencies,?\s*\)$/gm;
  const privateDeps = /^private_dependencies\s*=\s*\[([\s\S]*?)^\]/m.exec(app)?.[1] ?? '';
  if ([...app.matchAll(appMount)].length !== 1
      || [...app.matchAll(/^app\.include_router\(\s*research_api_router\b/gm)].length !== 1
      || !/^from app\.api\.router import api_router as research_api_router\s*$/m.test(app)
      || !/^from app\.core\.auth import get_research_principal\s*$/m.test(app)
      || !/^\s*Depends\(get_research_principal\),\s*$/m.test(privateDeps)
      || /^[^#\n]*\bmanagement_router\b/m.test(app)) {
    return fail(sourceFiles.app, 'could not prove one authenticated /api mount');
  }
  const settingsMount = /^api_router\.include_router\(\s*public_api\.management_router,\s*prefix="\/settings",\s*tags=\["settings"\],?\s*\)$/gm;
  if ([...mount.matchAll(settingsMount)].length !== 1
      || [...mount.matchAll(/^\w+\.include_router\(\s*public_api\.management_router\b/gm)].length !== 1) {
    return fail(sourceFiles.mount, 'could not prove one settings mount');
  }
  if (!/^management_router = APIRouter\(include_in_schema=False\)\s*$/m.test(handlers)) {
    return fail(sourceFiles.handlers, 'management router must be explicitly excluded from OpenAPI');
  }
  const leaked = Object.keys(publishedPaths ?? {}).filter((path) => path === PATH || path.startsWith(`${PATH}/`));
  if (leaked.length) return fail('data-engine/openapi.json', 'private key management path is in published OpenAPI');

  const get = /^@management_router\.get\("\/api-keys"\)\ndef list_api_keys\(db: Session = Depends\(get_db\)\):$/m;
  const post = /^@management_router\.post\("\/api-keys", status_code=201\)\ndef create_api_key\(body: CreateApiKeyIn, db: Session = Depends\(get_db\)\):$/m;
  const createModel = /^class CreateApiKeyIn\(BaseModel\):\n((?:[ \t]+\S[^\n]*\n)+)/m.exec(handlers)?.[1];
  const expectedFields = [
    'name: str = Field(min_length=1, max_length=120)',
    'scopes: list[str] | None = None',
    'expires_in_days: int | None = Field(default=None, ge=1, le=3650)',
    'rate_limit_per_minute: int | None = Field(default=None, ge=1, le=service.MAX_RATE_LIMIT)',
  ];
  if (!get.test(handlers) || !post.test(handlers)
      || createModel?.trim().split('\n').map((line) => line.trim()).join('\n') !== expectedFields.join('\n')) {
    return fail(sourceFiles.handlers, 'private methods, access signatures or POST body contract changed');
  }
  operations.add(`GET ${PATH}`);
  operations.add(`POST ${PATH}`);
  return { operations, problems };
}
