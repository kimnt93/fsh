import { createContext, useContext, type AnchorHTMLAttributes, type MouseEvent, type ReactNode } from "react";

// A link names where it leads (`to`); the app shell says how to get there. The real app gives its
// own router here, and no screen changes.

export interface Navigation {
  /** The address in the address bar for a place in the app. */
  href: (to: string) => string;
  go: (to: string) => void;
}

const Context = createContext<Navigation>({ href: (to) => to, go: () => undefined });

export function NavigationProvider({ value, children }: { value: Navigation; children: ReactNode }) {
  return <Context value={value}>{children}</Context>;
}

/** The anchor behind every link to a place in the app. Ctrl or a middle click opens a new tab, as everywhere. */
export function Anchor({ to, children, ...rest }: { to: string; children: ReactNode } & Omit<AnchorHTMLAttributes<HTMLAnchorElement>, "href">) {
  const navigation = useContext(Context);
  const press = (event: MouseEvent) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) {
      return;
    }
    event.preventDefault();
    navigation.go(to);
  };
  return (
    <a {...rest} href={navigation.href(to)} onClick={press}>
      {children}
    </a>
  );
}
