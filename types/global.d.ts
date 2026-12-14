declare global {
    type SignInFormData = {
            email: string;
            password: string;
            totpCode?: string;
        };

    type SignUpFormData = {
        fullName: string;
        username: string;
        email: string;
        password: string;
        country: string;
        acceptTerms: boolean;
        /** Campo trampa anti-bots (debe ir vacio) y token de formulario firmado por el servidor. */
        website?: string;
        formToken?: string;
    };

    type CountrySelectProps = {
        name: string;
        label: string;
        control: Control;
        error?: FieldError;
        required?: boolean;
    };

    type FormInputProps = {
        name: string;
        label: string;
        placeholder: string;
        type?: string;
        register: UseFormRegister;
        error?: FieldError;
        validation?: RegisterOptions;
        disabled?: boolean;
        value?: string;
        autoComplete?: string;
        hint?: string;
        autoFocus?: boolean;
    };

    type Option = {
        value: string;
        label: string;
    };

    type SelectFieldProps = {
        name: string;
        label: string;
        placeholder: string;
        options: readonly Option[];
        control: Control;
        error?: FieldError;
        required?: boolean;
    };

    type FooterLinkProps = {
        text: string;
        linkText: string;
        href: string;
    };

    type SearchCommandProps = {
        onNavigate?: () => void;
        renderAs?: 'button' | 'text' | 'icon';
        label?: string;
        initialStocks?: StockWithWatchlistStatus[];
    };

    type SearchCommandDialogProps = {
        onNavigate?: () => void;
        open: boolean;
        initialStocks?: StockWithWatchlistStatus[];
        /** Elemento al que devolver el foco al cerrar la paleta. */
        getFocusTarget: () => HTMLElement | null;
    };

    type User = {
        id: string;
        name: string;
        email: string;
    };

    type Stock = {
        symbol: string;
        name: string;
        exchange: string;
        type: string;
        /** Divisa verificada del listado (EUR para BME), si la fuente la conoce. */
        currency?: string;
        /** ISIN real si la fuente lo conoce (master); ausente = sin dato. */
        isin?: string;
    };

    type StockWithWatchlistStatus = Stock & {
        isInWatchlist: boolean;
        // Cobertura de ficha comprobada (lib/market/search-coverage):
        // solo la anota la búsqueda; ausente en otras fuentes.
        fichaCoverage?: 'covered' | 'unknown';
    };

    type FinnhubSearchResult = {
        symbol: string;
        description: string;
        displaySymbol?: string;
        type: string;
    };

    type FinnhubSearchResponse = {
        count: number;
        result: FinnhubSearchResult[];
    };

    type StockDetailsPageProps = {
        params: Promise<{
            symbol: string;
        }>;
    };

    type MarketNewsArticle = {
        id: number;
        headline: string;
        summary: string;
        source: string;
        url: string;
        datetime: number;
        category: string;
        related: string;
        image?: string;
    };

    type RawNewsArticle = {
        id: number;
        headline?: string;
        summary?: string;
        source?: string;
        url?: string;
        datetime?: number;
        image?: string;
        category?: string;
        related?: string;
    };

    type Alert = {
        id: string;
        symbol: string;
        company: string;
        alertName: string;
        currentPrice: number;
        alertType: 'upper' | 'lower';
        threshold: number;
        changePercent?: number;
    };
}

export {};