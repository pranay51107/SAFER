import { NavLink, Outlet } from "react-router-dom";
import { defaultPathForRole, navigationForRole } from "../utils/navigation";
import { StateMessage } from "../components/ui";
import { useNativeAuth } from "../components/AuthProvider";

export function AppLayout() {
  const { principal, isLoading, logout } = useNativeAuth();
  if (isLoading) return <StateMessage kind="loading">Loading access profile…</StateMessage>;
  if (!principal) return <StateMessage kind="error">Profile unavailable</StateMessage>;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <NavLink to={defaultPathForRole(principal.role)} className="brand"><span className="brand-mark">S</span><span>SAFER<small>INTELLIGENCE SYSTEMS</small></span></NavLink>
        <p className="nav-caption">WORKSPACE</p>
        <nav aria-label="Primary navigation">
          {navigationForRole(principal.role).map((item) => (
            <NavLink key={item.path} to={item.path} className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}>
              <span className="nav-dot" />{item.label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <span className="connection-indicator" /> System available
        </div>
      </aside>
      <main className="main-column">
        <header className="topbar">
          <div className="breadcrumb">AICUXORA <span>/</span> PS-07</div>
          <div className="user-menu">
            <div className="user-copy"><strong>{principal.email}</strong><span>{principal.role.replaceAll("_", " ")}</span></div>
            <button className="button button-quiet" onClick={() => void logout()}>Sign out</button>
          </div>
        </header>
        <div className="page-content"><Outlet /></div>
      </main>
    </div>
  );
}
