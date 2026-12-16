import {render,screen} from '@testing-library/react';
import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest';
import PaperTradingPage from '@/app/(root)/paper-trading/page';
const mocks=vi.hoisted(()=>({account:vi.fn(),history:vi.fn(),valuation:vi.fn()}));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers({ 'accept-language': 'es-ES' }),
}));
vi.mock('next/cache',()=>({revalidatePath:vi.fn()}));
vi.mock('@/lib/actions/manual-demo.actions',()=>({getManualDemoAccount:mocks.account,getManualDemoValuation:mocks.valuation,getManualDemoHistory:mocks.history,placeManualOrder:vi.fn(),convertManualDemoCurrency:vi.fn(),registerManualDemoSplit:vi.fn()}));
vi.mock('@/lib/actions/demo-option-chain.actions',()=>({getDemoOptionChain:vi.fn()}));
// Hermético: sin este mock la página resuelve la sesión real contra MongoDB
// (getAuth -> connectToDatabase) y el test depende de que haya un Mongo
// alcanzable; el MONGODB_URI de arriba solo gobierna la lógica de fixtures.
vi.mock('@/lib/auth/require-user',()=>({requireAuthenticatedUser:async()=>({id:'u1',tradingHorizon:null})}));
// Panel servidor asíncrono que fetchea al backend: sin mock suspende todo el
// árbol renderizado (body vacío) y hace llamadas de red reales.
vi.mock('@/components/paper-trading/BehaviorSimPanel',()=>({BehaviorSimPanel:()=>null}));
vi.mock('next/navigation',()=>({useRouter:()=>({refresh:vi.fn()}),useSearchParams:()=>new URLSearchParams()}));
vi.mock('@/components/search/TickerSearchInput',()=>({TickerSearchInput:()=>null}));
vi.mock('@/components/ui/page-header',()=>({PageHeader:()=>null}));
beforeEach(()=>{ vi.stubGlobal('matchMedia',()=>({ matches:false, addEventListener:vi.fn(), removeEventListener:vi.fn() })); });
afterEach(()=>{ vi.unstubAllEnvs(); vi.unstubAllGlobals(); });
describe('paper-trading example data notice',()=>{
 it('labels local fixtures when Mongo is absent',async()=>{
  vi.stubEnv('NODE_ENV','development');vi.stubEnv('MONGODB_URI','');
  render(await PaperTradingPage());
  expect(screen.getByRole('note')).toHaveTextContent('Datos de ejemplo: la cuenta no está conectada');
  expect(screen.getByRole('note')).toHaveTextContent('registrar operaciones fallará');
  expect(mocks.account).not.toHaveBeenCalled();
 });
 it.each([['production',''],['development','mongodb://test.invalid/local']])('does not label fetched account as fixtures (%s)',async(env,uri)=>{
  vi.stubEnv('NODE_ENV',env);vi.stubEnv('MONGODB_URI',uri);
  mocks.account.mockResolvedValue({ok:false,message:'Cuenta no disponible'});
  mocks.history.mockResolvedValue({ok:false,message:'Sin historial'});
  mocks.valuation.mockResolvedValue({ok:false});
  render(await PaperTradingPage());
  expect(screen.queryByRole('note')).not.toBeInTheDocument();
  expect(screen.getByText(/Cuenta no disponible/)).toBeVisible();
 });
});
