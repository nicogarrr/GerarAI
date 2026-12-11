'use client';

import { Search } from 'lucide-react';
import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { openBrain } from '@/lib/brain/open-brain';
import { markEarlyOpenHydrated } from '@/lib/early-open';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

/** Pregunta de la ficha: no tiene chat propio, la lleva al Cerebro con el ticker puesto. */
export default function BrainAskForm({ ticker, locale = 'es' }: { ticker: string; locale?: Locale }) {
  const t = createTranslator(locale);
  const [question, setQuestion] = useState('');
  return (
    <form
      aria-label={t('research.brainAskForm.formAria', { ticker })}
      className="flex flex-col gap-3 sm:flex-row"
      onSubmit={(event) => {
        event.preventDefault();
        const text = question.trim();
        if (text.length < 3) return;
        openBrain({ ticker, question: text });
        setQuestion('');
      }}
    >
      <Input
        name="chat"
        value={question}
        onChange={(event) => setQuestion(event.target.value)}
        placeholder={t('research.brainAskForm.placeholder', { ticker })}
        aria-label={t('research.brainAskForm.askAria', { ticker })}
        minLength={3}
        maxLength={2000}
        required
        className="h-11 text-base sm:h-9 sm:text-sm"
      />
      <Button type="submit" ref={markEarlyOpenHydrated} data-early-open="brain" data-early-open-detail={JSON.stringify({ ticker })} data-early-open-question="chat" className="min-h-[44px] sm:min-h-0">
        <Search aria-hidden="true" className="mr-2 h-4 w-4" />
        {t('research.brainAskForm.submit')}
      </Button>
    </form>
  );
}
