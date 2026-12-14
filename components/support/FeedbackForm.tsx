'use client';

import { useState } from 'react';
import { usePathname } from 'next/navigation';

import { FEEDBACK_MESSAGE_MAX } from '@/lib/support/feedback';
import { useT } from '@/lib/i18n/client';

type State = 'idle' | 'sending' | 'sent' | 'email' | 'unavailable' | 'limited' | 'failed';

/**
 * Formulario de contacto público (pestaña Contacto de /help, página
 * pública): sin sesión se pide un correo de respuesta; con sesión el
 * servidor usa el de la cuenta. Honeypot anti-bots como en «Pedir acceso».
 * Si el canal está apagado o sin SMTP se dice tal cual, sin inventar un
 * correo alternativo que quizá no está publicado. Nunca se finge un envío.
 */
export default function FeedbackForm() {
    const t = useT();
    const pathname = usePathname();
    const [category, setCategory] = useState<string>('bug');
    const [email, setEmail] = useState('');
    const [website, setWebsite] = useState('');
    const [message, setMessage] = useState('');
    const [state, setState] = useState<State>('idle');

    const submit = async (event: React.FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        setState('sending');
        try {
            const response = await fetch('/api/support/feedback', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ category, message, email, website, page: pathname ?? '/help' }),
            });
            if (response.status === 202) {
                setState('sent');
                setMessage('');
            } else if (response.status === 400) setState('email');
            else if (response.status === 503) setState('unavailable');
            else if (response.status === 429) setState('limited');
            else setState('failed');
        } catch {
            setState('failed');
        }
    };

    return (
        <form method="post" onSubmit={submit} className="relative mx-auto mt-8 max-w-xl text-left">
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
            <label htmlFor="feedback-email" className="mt-4 block text-sm font-medium text-gray-200">
                {t('help.feedback.email')}
            </label>
            <input
                id="feedback-email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                maxLength={254}
                placeholder={t('help.feedback.emailPlaceholder')}
                className="mt-1 min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 text-gray-100 placeholder:text-gray-500 focus:border-teal-500 focus-visible:ring-2 focus-visible:ring-ring"
            />
            {/* Campo trampa: fuera de pantalla y fuera del orden de tabulación. */}
            <div aria-hidden="true" className="absolute -left-[9999px] h-0 w-0 overflow-hidden">
                <label htmlFor="feedback-website">{t('auth.accessRequest.honeypotLabel')}</label>
                <input id="feedback-website" name="website" tabIndex={-1} autoComplete="off"
                    value={website} onChange={(e) => setWebsite(e.target.value)} />
            </div>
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
                className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 text-gray-100 placeholder:text-gray-500 focus:border-teal-500 focus-visible:ring-2 focus-visible:ring-ring"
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
            {state === 'email' ? (
                <p role="alert" className="mt-3 text-sm text-red-300">{t('help.feedback.emailRequired')}</p>
            ) : null}
            {state === 'unavailable' ? (
                <p role="alert" className="mt-3 text-sm text-gray-400">{t('help.feedback.unavailable')}</p>
            ) : null}
            {state === 'limited' ? (
                <p role="alert" className="mt-3 text-sm text-gray-400">{t('help.feedback.limited')}</p>
            ) : null}
            {state === 'failed' ? (
                <p role="alert" className="mt-3 text-sm text-red-300">{t('help.feedback.failed')}</p>
            ) : null}
        </form>
    );
}
