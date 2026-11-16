import { NavLink, useLocation } from "react-router-dom";
import { useSlidingIndicator } from "../hooks/useSlidingIndicator";
import { preloadRoute } from "../routePreload";
import { PRIMARY_NAV } from "./navItems";

// Bottom tab bar below 768px; floating header pill at 768px and wider (CSS only, same DOM).
// NavLink sets aria-current="page" on the active item.
// Hover, focus and press start the route's chunk download, so the page is ready when the tap lands.
export function PrimaryNav() {
  const { pathname } = useLocation();
  // At 768px and wider one lozenge element slides under the current tab (clip-path only, see motion.css).
  const navRef = useSlidingIndicator<HTMLElement>({
    itemSelector: ".primary-nav-link",
    activeSelector: '.primary-nav-link[aria-current="page"]',
    activeKey: pathname,
  });
  return (
    <nav aria-label="Primary" className="primary-nav" ref={navRef}>
      <span className="sliding-indicator" aria-hidden="true" />
      <ul className="primary-nav-list">
        {PRIMARY_NAV.map(({ path, label, Icon, end }) => (
          <li key={path}>
            <NavLink
              to={path}
              end={end}
              className="primary-nav-link"
              onPointerEnter={() => preloadRoute(path)}
              onFocus={() => preloadRoute(path)}
              onPointerDown={() => preloadRoute(path)}
            >
              <Icon className="primary-nav-icon" />
              <span className="primary-nav-label" data-label={label}>
                {label}
              </span>
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}
