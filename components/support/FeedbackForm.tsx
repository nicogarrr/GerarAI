'use client';

import { useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';

import { FEEDBACK_MESSAGE_MAX } from '@/lib/support/feedback';
import { useT } from '@/lib/i18n/client';

type State = 'idle' | 'sending' | 'sent' | 'auth' | 'unavailable' | 'limited' | 'failed';

/**
 * Formulario de feedback para usuarios con sesión (pestaña Contacto de
 * /help). El servidor lo envía por correo al buzón de soporte; si el
 * canal está apagado o sin SMTP, se dice tal cual y queda el correo
 * publicado como alternativa. Nunca se finge un envío.
 */
export default function FeedbackForm() {
    const t = useT();
    const pathname = usePathname();
    const [category, setCategory] = useState<string>('bug');
    const [message, setMessage] = useState('');
    const [state, setState] = useState<State>('idle');

    const submit = async (event: React.FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        setState('sending');
        try {
            const response = await fetch('/api/support/feedback', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ category, message, page: pathname ?? '/help' }),
            });
            if (response.status === 202) {
                setState('sent');
                setMessage('');
            } else if (response.status === 401) setState('auth');
            else if (response.status === 503) setState('unavailable');
            else if (response.status === 429) setState('limited');
            else setState('failed');
        } catch {
            setState('failed');
        }
    };

    return (
        <form method="post" onSubmit={submit} className="mx-auto mt-8 max-w-xl text-left">
            <h3 className="text-lg font-semibold text-gray-100">{t('help.feedback.title')}</h3>
            <p className="mt-1 text-sm text-gray-400">{t('help.feedback.text')}</p>
            <label htmlFor="feedback-category" className="mt-4 block text-sm font-medium text-gray-200">
                {t('help.feedback.category')}
            </label>
            <select
                id="feedback-category"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="mt-1 min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 text-gray-100"
            >
                <option value="bug">{t('help.feedback.categories.bug')}</option>
                <option value="data">{t('help.feedback.categories.data')}</option>
                <option value="account">{t('help.feedback.categories.account')}</option>
                <option value="idea">{t('help.feedback.categories.idea')}</option>
                <option value="other">{t('help.feedback.categories.other')}</option>
            </select>
            <label htmlFor="feedback-message" className="mt-4 block text-sm font-medium text-gray-200">
                {t('help.feedback.message')}
            </label>
            <textarea
                id="feedback-message"
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                required
                minLength={10}
                maxLength={FEEDBACK_MESSAGE_MAX}
                rows={5}
                placeholder={t('help.feedback.placeholder')}
                className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 text-gray-100 placeholder:text-gray-500 focus:border-teal-500 focus:outline-none"
            />
            <button
                type="submit"
                disabled={state === 'sending'}
                className="mt-4 inline-flex min-h-11 items-center rounded-md border border-teal-800 px-4 py-2 text-sm text-teal-200 hover:border-teal-600 disabled:opacity-50"
            >
                {state === 'sending' ? t('help.feedback.sending') : t('help.feedback.send')}
            </button>
            {state === 'sent' ? (
                <p role="status" className="mt-3 text-sm text-teal-300">{t('help.feedback.sent')}</p>
            ) : null}
            {state === 'auth' ? (
                <p role="alert" className="mt-3 text-sm text-amber-300">
                    {t('help.feedback.authRequired')}{' '}
                    <Link href="/sign-in" className="underline">{t('help.feedback.signIn')}</Link>
                </p>
            ) : null}
            {state === 'unavailable' ? (
                <p role="alert" className="mt-3 text-sm text-amber-300">{t('help.feedback.unavailable')}</p>
            ) : null}
            {state === 'limited' ? (
                <p role="alert" className="mt-3 text-sm text-amber-300">{t('help.feedback.limited')}</p>
            ) : null}
            {state === 'failed' ? (
                <p role="alert" className="mt-3 text-sm text-red-300">{t('help.feedback.failed')}</p>
            ) : null}
        </form>
    );
}
