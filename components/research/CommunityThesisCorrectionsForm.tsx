'use client';

import { useState } from 'react';

import { MutationForm } from '@/components/forms/MutationForm';
import {
  checkCommunityThesisCorrections,
  type CommunityThesisCorrection,
} from '@/lib/actions/community-theses.actions';
import { useT } from '@/lib/i18n/client';
import { safeHttpUrl } from '@/lib/safe-http-url';

export function CommunityThesisCorrectionsForm({ id, buttonClassName }: { id: number; buttonClassName: string }) {
  const t = useT();
  const [preview, setPreview] = useState<CommunityThesisCorrection[] | null>(null);

  return (
    <div>
      <MutationForm action={async () => {
        setPreview(null);
        const result = await checkCommunityThesisCorrections(id);
        if (result.ok && result.correctionsPreview) {
          setPreview(result.correctionsPreview);
          return { ...result, message: t('research.communityTheses.correctionsPreview') };
        }
        return result;
      }}>
        <button className={buttonClassName} type="submit">{t('research.communityTheses.checkCorrections')}</button>
      </MutationForm>
      {preview !== null ? (
        <section className="mt-2 rounded-lg border border-gray-700 p-3 text-sm text-gray-300" aria-live="polite">
          <h4 className="font-semibold">{t('research.communityTheses.correctionsPreview')}</h4>
          {preview.length === 0 ? <p>{t('research.communityTheses.correctionsPreviewEmpty')}</p> : (
            <ul className="mt-2 grid gap-2">
              {preview.map((item) => (
                <li key={item.id}>
                  <p>{item.correction}</p>
                  <blockquote className="mt-1 border-l-2 border-gray-700 pl-2">{item.claim_excerpt}</blockquote>
                  {item.citation.news_url && /^https?:\/\//i.test(item.citation.news_url) && item.citation.news_title ? (
                    <a className="text-teal-300 underline" href={safeHttpUrl(item.citation.news_url) ?? undefined}
                      rel="noreferrer" target="_blank">{item.citation.news_title}</a>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </section>
      ) : null}
    </div>
  );
}
