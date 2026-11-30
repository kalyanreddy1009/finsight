import { NavLink } from "react-router-dom";
import { preloadRoute } from "../routePreload";
import { PRIMARY_NAV } from "./navItems";

// Left rail from 48rem (icons only between 48rem and 64rem, icon and label from 64rem); bottom tab bar below
// 48rem. Same DOM at every width; CSS places it (layout.css). NavLink sets aria-current="page" on the active item.
// The label stays in the DOM at every width. The tooltip is a sibling of the link, so the link's text stays the label.
// Hover, focus and press start the route's chunk download, so the page is ready when the tap lands.
export function PrimaryNav() {
  return (
    <nav aria-label="Primary" className="primary-nav">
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
            <span className="primary-nav-tooltip" aria-hidden="true">
              {label}
            </span>
          </li>
        ))}
      </ul>
    </nav>
  );
}
