/**
 * The bottom tab bar, below `sm` only.
 *
 * The top bar keeps the wordmark, search and the theme toggle at every width;
 * what it cannot keep on a phone is the nav cluster, which is why About and the
 * account collapse to icons up there and reappear as labelled tabs down here.
 * Four tabs, matching the comp: Feed, Categories, Saved, You. Icons only
 * (`TabIcons.tsx`), each named by its `aria-label`.
 *
 * "Categories" opens the drawer rather than navigating, so it is a `<button>`
 * among links. That asymmetry is deliberate and is why the drawer state is
 * duplicated here rather than lifted: two independent triggers for one panel is
 * simpler than one panel with two owners, and the panel itself is stateless.
 */

import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { useReader } from "@/features/reader/auth";
import { CategoryDrawer } from "./CategoryDrawer";
import { useLoginPopup } from "./LoginPopup";
import { TAB_BAR, tabButton } from "./styles";
import { GridIcon, HomeIcon, ProfileIcon, SavedIcon } from "./TabIcons";

export function MobileTabBar() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const { signedIn } = useReader();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const openLogin = useLoginPopup();

  // `open` is what a tab without a route does instead of navigating.
  const tabs = [
    { name: "Feed", to: "/", Icon: HomeIcon },
    { name: "Categories", to: null, open: () => setDrawerOpen(true), Icon: GridIcon },
    { name: "Saved", to: "/you", Icon: SavedIcon },
    // "Sign in", not "Join": the header shows neither on a phone, and a
    // returning reader has no other way in. The popup also creates accounts.
    signedIn
      ? { name: "You", to: "/you", Icon: ProfileIcon }
      : { name: "Sign in", to: null, open: () => openLogin(), Icon: ProfileIcon },
  ];

  return (
    <>
      <nav className={TAB_BAR} aria-label="Sections">
        {tabs.map((tab) => (
          <button
            key={tab.name}
            onClick={() => (tab.to ? navigate(tab.to) : tab.open?.())}
            aria-current={tab.to && pathname === tab.to ? "page" : undefined}
            aria-label={tab.name}
            className={tabButton(Boolean(tab.to) && pathname === tab.to)}
          >
            <tab.Icon />
          </button>
        ))}
      </nav>

      <CategoryDrawer open={drawerOpen} onClose={() => setDrawerOpen(false)} />
    </>
  );
}
