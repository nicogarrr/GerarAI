import { useEffect, useState } from 'react';
import { readHomeSection, type HomeUrl, type HomeSectionResult } from '@/lib/home/read-section';

type HomeSectionOptions<T> = {
    url: HomeUrl;
    isData: (value: unknown) => value is T;
    fallback: T;
};

/** Las opciones son constantes de módulo. El mismo GET sirve carga y reintento. */
export function useHomeSection<T>(options: HomeSectionOptions<T>) {
    const [attempt, setAttempt] = useState(0);
    const [completed, setCompleted] = useState<{ attempt: number; result: HomeSectionResult<T> }>();
    useEffect(() => {
        const controller = new AbortController();
        void readHomeSection(options.url, options.isData, options.fallback, controller.signal).then((result) => {
            if (!controller.signal.aborted) setCompleted({ attempt, result });
        });
        return () => controller.abort();
    }, [attempt, options]);
    const result = completed?.attempt === attempt ? completed.result : undefined;
    return { data: result?.data ?? options.fallback, error: result?.error ?? null, loading: !result, retry: () => setAttempt((n) => n + 1) };
}
