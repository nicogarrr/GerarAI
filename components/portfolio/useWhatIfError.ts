import { useEffect, useId, useState } from 'react';

// Cada panel anuncia su propio error. Un fallo del servicio no invalida ningún campo.
export function useWhatIfError<Field extends string>() {
    const id = useId();
    const errorId = `${id}-error`;
    const [error, setError] = useState<{ field?: Field; message: string } | null>(null);

    // Después de montar el aviso, incluso si se reintenta con el mismo valor.
    useEffect(() => {
        if (error?.field) document.getElementById(`${id}-${error.field}`)?.focus();
    }, [error, id]);

    function fieldProps(field: Field, hintId?: string) {
        const invalid = error?.field === field;
        return {
            id: `${id}-${field}`,
            'aria-invalid': invalid || undefined,
            'aria-describedby': invalid ? errorId : hintId,
        };
    }

    return { error, setError, errorId, fieldProps };
}
