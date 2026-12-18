'use client';

import React from 'react'
import Link from "next/link";
import { useAuthPublicHref } from '@/components/auth/AuthNavigationLocale';

const FooterLink = ({text, linkText, href}: FooterLinkProps)  => {
    const authHref = useAuthPublicHref();
    return (
        <div className="text-center pt-1">
            <p className="text-base leading-6 text-gray-500">
                {text}{` `}
                <Link href={authHref(href)} className="footer-link inline-flex min-h-11 items-center">
                    {linkText}
                </Link>
            </p>
        </div>
    )
}
export default FooterLink
