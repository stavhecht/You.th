/**
 * The site's own line icons: home, categories, saved, profile.
 *
 * Drawn from the comps rather than taken from lucide so the tab bar has its own
 * look. Transparent, and stroked in `currentColor`, so each one takes the text
 * colour it sits in and follows the light and dark themes with no second set.
 */

import type { SVGProps } from "react";

type IconProps = SVGProps<SVGSVGElement> & { size?: number };

function Icon({ size = 24, children, ...rest }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      {...rest}
    >
      {children}
    </svg>
  );
}

export function HomeIcon(props: IconProps) {
  // The right wall stops short of the floor, as in the comp.
  return (
    <Icon {...props}>
      <path d="M21 20.1a1 1 0 0 1-1 .8h-8.1a1 1 0 0 1-1-1v-4.6a2.2 2.2 0 0 0-4.4 0v4.6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-8.3a1.2 1.2 0 0 1 .4-.9l7.9-6.6a1.1 1.1 0 0 1 1.4 0l7.9 6.6a1.2 1.2 0 0 1 .4.9v6.7" />
    </Icon>
  );
}

export function GridIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <rect x="4" y="4" width="7" height="7" rx="2" />
      <rect x="13" y="4" width="7" height="7" rx="2" />
      <rect x="4" y="13" width="7" height="7" rx="2" />
      <rect x="13" y="13" width="7" height="7" rx="2" />
    </Icon>
  );
}

export function SavedIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M7.5 8a4.5 4.5 0 0 1 9 0v12.2a.6.6 0 0 1-1 .4L12 16.5l-3.5 4.1a.6.6 0 0 1-1-.4z" />
    </Icon>
  );
}

export function ProfileIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <rect x="8.6" y="3.5" width="6.8" height="9" rx="3.4" />
      <path d="M3.5 20.5C4 15.8 7.6 12.6 12 12.6s8 3.2 8.5 7.9" />
    </Icon>
  );
}
