import type { ReactNode, SVGProps } from "react";

function Svg({ children, ...p }: SVGProps<SVGSVGElement> & { children: ReactNode }) {
    return (
        <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8"
            strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...p}>
            {children}
        </svg>
    );
}
export const Sparkle = (p: SVGProps<SVGSVGElement>) => (
    <Svg {...p}><path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z" /><path d="M19 16l.7 1.8L21.5 18.5l-1.8.7L19 21l-.7-1.8-1.8-.7 1.8-.7L19 16z" /></Svg>
);
export const Plus = (p: SVGProps<SVGSVGElement>) => <Svg {...p}><path d="M12 5v14M5 12h14" /></Svg>;
export const ArrowUp = (p: SVGProps<SVGSVGElement>) => <Svg {...p}><path d="M12 19V5M5 12l7-7 7 7" /></Svg>;
export const Stop = (p: SVGProps<SVGSVGElement>) => <Svg {...p} fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2.5" /></Svg>;
export const Menu = (p: SVGProps<SVGSVGElement>) => <Svg {...p}><path d="M4 7h16M4 12h16M4 17h10" /></Svg>;
export const Sun = (p: SVGProps<SVGSVGElement>) => <Svg {...p}><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></Svg>;
export const Moon = (p: SVGProps<SVGSVGElement>) => <Svg {...p}><path d="M21 12.8A9 9 0 1111.2 3a7 7 0 009.8 9.8z" /></Svg>;
export const Copy = (p: SVGProps<SVGSVGElement>) => <Svg {...p}><rect x="9" y="9" width="11" height="11" rx="2.5" /><path d="M5 15V6.5A2.5 2.5 0 017.5 4H15" /></Svg>;
export const Check = (p: SVGProps<SVGSVGElement>) => <Svg {...p}><path d="M5 12.5l4.5 4.5L19 7.5" /></Svg>;
export const Trash = (p: SVGProps<SVGSVGElement>) => <Svg {...p}><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 002 2h6a2 2 0 002-2l1-12M9 7V4h6v3" /></Svg>;
export const Clock = (p: SVGProps<SVGSVGElement>) => <Svg {...p}><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></Svg>;
export const Calc = (p: SVGProps<SVGSVGElement>) => <Svg {...p}><rect x="5" y="3" width="14" height="18" rx="3" /><path d="M8.5 7.5h7M9 12h.01M12 12h.01M15 12h.01M9 16h.01M12 16h.01M15 16h.01" /></Svg>;
export const Note = (p: SVGProps<SVGSVGElement>) => <Svg {...p}><path d="M6 3h9l4 4v13a1 1 0 01-1 1H6a1 1 0 01-1-1V4a1 1 0 011-1z" /><path d="M15 3v4h4M8.5 12h7M8.5 16h5" /></Svg>;
export const Key = (p: SVGProps<SVGSVGElement>) => <Svg {...p}><circle cx="8" cy="15" r="4" /><path d="M11 12l9-9M16 7l3 3" /></Svg>;
