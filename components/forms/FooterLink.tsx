import React from 'react'
import Link from "next/link";

const FooterLink = ({text, linkText, href}: FooterLinkProps)  => {
    return (
        <div className="text-center pt-4">
            <p className="text-sm text-gray-500">
                {text}{` `}
                <Link href={href} className="footer-link inline-flex min-h-11 items-center">
                    {linkText}
                </Link>
            </p>
        </div>
    )
}
export default FooterLink
